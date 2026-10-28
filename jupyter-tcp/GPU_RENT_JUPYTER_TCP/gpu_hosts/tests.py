import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from rentals.models import Rental

from .models import GPUDevice, GPUHost


class AgentApiFixture:
    def setUp(self):
        self.owner = get_user_model().objects.create_user("host-owner", password="pass-12345")
        self.host = GPUHost.objects.create(owner=self.owner, name="host", sharing_enabled=True)
        self.gpu = GPUDevice.objects.create(
            host=self.host, gpu_index=0, name="Fake GPU", vram_gb=16, is_enabled=True
        )
        self.tokens = {str(self.host.pk): "test-agent-secret"}
        self.headers = {"HTTP_AUTHORIZATION": "Bearer test-agent-secret"}

    def post(self, name, data=None, headers=None):
        return self.client.post(
            reverse(f"gpu_hosts:{name}", args=[self.host.pk]),
            data=json.dumps(data or {}),
            content_type="application/json",
            secure=True,
            **(self.headers if headers is None else headers),
        )



class AgentApiTests(AgentApiFixture, TestCase):
    @override_settings(GPU_AGENT_TOKENS={})
    def test_heartbeat_rejects_unconfigured_host_token(self):
        self.assertEqual(self.post("heartbeat").status_code, 403)
        self.host.refresh_from_db()
        self.assertEqual(self.host.connection_status, GPUHost.ConnectionStatus.UNKNOWN)

    def test_heartbeat_rejects_wrong_token_and_accepts_correct_one(self):
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.assertEqual(
                self.post("heartbeat", headers={"HTTP_AUTHORIZATION": "Bearer wrong"}).status_code,
                403,
            )
            self.assertEqual(self.post("heartbeat").status_code, 200)
        self.host.refresh_from_db()
        self.assertEqual(self.host.connection_status, GPUHost.ConnectionStatus.ONLINE)
        self.assertIsNotNone(self.host.last_heartbeat_at)

    def test_insecure_non_loopback_agent_request_is_rejected(self):
        with override_settings(GPU_AGENT_TOKENS=self.tokens, DEBUG=True):
            response = self.client.post(
                reverse("gpu_hosts:heartbeat", args=[self.host.pk]),
                HTTP_AUTHORIZATION="Bearer test-agent-secret",
                REMOTE_ADDR="203.0.113.5",
            )
        self.assertEqual(response.status_code, 403)

    def test_claim_is_single_use_and_ready_requires_healthy_report(self):
        rental = Rental.objects.create(
            user=self.owner, assigned_gpu=self.gpu, status=Rental.Status.STARTING,
            duration_minutes=60,
        )
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.post("heartbeat")
            claim = self.post("claim")
            self.assertEqual(claim.status_code, 200)
            job = claim.json()
            self.assertEqual(job["operation"], "start")
            self.assertEqual(job["rental_id"], rental.pk)
            self.assertEqual(job["gpu_index"], 0)
            self.assertEqual(self.post("claim").status_code, 204)
            bad = self.post("report", {
                "rental_id": rental.pk, "claim_id": "00000000-0000-0000-0000-000000000000",
                "operation": "start", "success": True, "healthy": True,
                "container_id": "fake-1", "runtime_mode": "fake",
            })
            self.assertEqual(bad.status_code, 409)
            rental.refresh_from_db()
            self.assertEqual(rental.status, Rental.Status.STARTING)
            good = self.post("report", {
                "rental_id": rental.pk, "claim_id": job["claim_id"],
                "operation": "start", "success": True, "healthy": True,
                "container_id": "fake-1", "runtime_mode": "fake",
            })
            self.assertEqual(good.status_code, 200)
            self.assertEqual(self.post("report", {
                "rental_id": rental.pk, "claim_id": job["claim_id"],
                "operation": "start", "success": True, "healthy": True,
                "container_id": "fake-1", "runtime_mode": "fake",
            }).status_code, 200)
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.READY)
        self.assertEqual(rental.container_id, "fake-1")
        self.assertEqual(rental.runtime_mode, "fake")
        self.assertIsNotNone(rental.started_at)
        self.assertEqual(rental.expires_at, rental.started_at + timedelta(minutes=60))

    def test_unhealthy_start_cannot_be_ready(self):
        rental = Rental.objects.create(
            user=self.owner, assigned_gpu=self.gpu, status=Rental.Status.STARTING
        )
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.post("heartbeat")
            job = self.post("claim").json()
            response = self.post("report", {
                "rental_id": rental.pk, "claim_id": job["claim_id"],
                "operation": "start", "success": True, "healthy": False,
                "container_id": "fake-1", "runtime_mode": "fake",
            })
        self.assertEqual(response.status_code, 400)
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.STARTING)

    def test_stale_start_claim_is_not_issued_again(self):
        rental = Rental.objects.create(
            user=self.owner, assigned_gpu=self.gpu, status=Rental.Status.STARTING
        )
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.post("heartbeat")
            self.assertEqual(self.post("claim").status_code, 200)
            Rental.objects.filter(pk=rental.pk).update(
                agent_claimed_at=timezone.now() - timedelta(hours=1)
            )
            self.assertEqual(self.post("claim").status_code, 204)


class FakeExecutorTests(TestCase):
    def test_allowed_framework_creates_and_stops_only_owned_container(self):
        from .executors import ContainerNotOwned, FakeExecutor

        executor = FakeExecutor(images={"pytorch": "simulation/pytorch:1"})
        container = executor.start(rental_id=7, framework="pytorch", gpu_index=0)
        self.assertEqual(container.container_id, "fake-rental-7")
        self.assertEqual(container.image, "simulation/pytorch:1")
        self.assertTrue(executor.status(7, container.container_id).healthy)
        with self.assertRaises(ContainerNotOwned):
            executor.stop(8, container.container_id)
        executor.stop(7, container.container_id)
        self.assertFalse(executor.status(7, container.container_id).healthy)
        executor.stop(7, container.container_id)

    def test_unknown_framework_is_rejected(self):
        from .executors import FakeExecutor, ImageNotAllowed

        with self.assertRaises(ImageNotAllowed):
            FakeExecutor(images={"pytorch": "simulation/pytorch:1"}).start(
                rental_id=1, framework="shell", gpu_index=0
            )


class AgentWorkerTests(AgentApiFixture, TestCase):
    def test_fake_worker_claims_starts_and_reports_ready(self):
        from .agent_worker import AgentWorker
        from .executors import FakeExecutor

        rental = Rental.objects.create(
            user=self.owner, assigned_gpu=self.gpu, status=Rental.Status.STARTING
        )

        class TestTransport:
            def __init__(self, outer):
                self.outer = outer

            def post(self, endpoint, payload):
                response = self.outer.post(endpoint, payload)
                return response.status_code, response.json() if response.content else None

        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            worker = AgentWorker(
                TestTransport(self), FakeExecutor(images={"pytorch": "simulation/pytorch:1"})
            )
            self.assertEqual(worker.run_once(), "start")
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.READY)
        self.assertEqual(rental.container_id, f"fake-rental-{rental.pk}")

    def test_rejected_start_report_cleans_up_simulated_container(self):
        from .agent_worker import AgentTransportError, AgentWorker
        from .executors import FakeExecutor

        class RejectingTransport:
            def post(self, endpoint, payload):
                if endpoint == "heartbeat":
                    return 200, {}
                if endpoint == "claim":
                    return 200, {
                        "rental_id": 7, "claim_id": "stale", "operation": "start",
                        "framework": "pytorch", "gpu_index": 0,
                    }
                return 409, {"error": "stale claim"}

        executor = FakeExecutor(images={"pytorch": "simulation/pytorch:1"})
        with self.assertRaises(AgentTransportError):
            AgentWorker(RejectingTransport(), executor).run_once()
        self.assertFalse(executor.status(7, "fake-rental-7").healthy)

    def test_uncertain_start_failure_keeps_gpu_reserved_for_cleanup(self):
        from .agent_worker import AgentWorker
        from .executors import FakeExecutor

        rental = Rental.objects.create(
            user=self.owner, assigned_gpu=self.gpu, status=Rental.Status.STARTING
        )

        class UncertainExecutor(FakeExecutor):
            def start(self, *, rental_id, framework, gpu_index):
                raise RuntimeError("Response lost after possible container creation")

        class TestTransport:
            def post(inner_self, endpoint, payload):
                response = self.post(endpoint, payload)
                return response.status_code, response.json() if response.content else None

        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.assertEqual(AgentWorker(TestTransport(), UncertainExecutor()).run_once(), "start")
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.STOPPING)
        self.assertIsNone(rental.ended_at)
