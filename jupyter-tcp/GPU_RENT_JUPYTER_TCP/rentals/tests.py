from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta
import json
from concurrent.futures import ThreadPoolExecutor

from gpu_hosts.models import GPUDevice, GPUHost

from .models import Rental


class RentalFormTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("student", password="test-pass-123")
        self.other = get_user_model().objects.create_user("other", password="test-pass-123")
        self.url = reverse("rentals:create")
        self.valid_data = {
            "framework": "pytorch",
            "min_vram_gb": 12,
            "duration_minutes": 90,
        }

    def test_login_required_for_get_and_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.post(self.url, self.valid_data).status_code, 302)
        self.assertEqual(Rental.objects.count(), 0)

    def test_anonymous_user_can_reach_login_and_return_to_rentals(self):
        response = self.client.get(self.url, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "registration/login.html")
        login = self.client.post(
            "/accounts/login/?next=/rentals/",
            {"username": "student", "password": "test-pass-123"},
        )
        self.assertRedirects(login, self.url)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_logged_in_user_creates_queued_rental_with_submitted_fields(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, self.valid_data)
        rental = Rental.objects.get()
        self.assertRedirects(response, reverse("rentals:detail", args=[rental.pk]))
        self.assertEqual(rental.user, self.user)
        self.assertEqual(rental.framework, "pytorch")
        self.assertEqual(rental.min_vram_gb, 12)
        self.assertEqual(rental.duration_minutes, 90)
        self.assertEqual(rental.status, Rental.Status.QUEUED)
        self.assertIsNone(rental.assigned_gpu)

    def test_invalid_form_values_are_rejected(self):
        self.client.force_login(self.user)
        for changes in (
            {"framework": "shell"},
            {"min_vram_gb": 0},
            {"duration_minutes": 14},
            {"duration_minutes": 241},
        ):
            with self.subTest(changes=changes):
                response = self.client.post(self.url, self.valid_data | changes)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["form"].is_valid())
        self.assertEqual(Rental.objects.count(), 0)

    def test_csrf_protects_post(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.valid_data).status_code, 403)
        page = client.get(self.url)
        token = page.cookies["csrftoken"].value
        self.assertEqual(
            client.post(self.url, self.valid_data, HTTP_X_CSRFTOKEN=token).status_code,
            302,
        )
        self.assertEqual(Rental.objects.count(), 1)

    def test_user_cannot_read_another_users_rental(self):
        rental = Rental.objects.create(user=self.other)
        self.client.force_login(self.user)
        self.assertEqual(
            self.client.get(reverse("rentals:detail", args=[rental.pk])).status_code,
            404,
        )


class SchedulerTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("provider", password="test-pass-123")
        self.host = GPUHost.objects.create(
            owner=self.user,
            name="local-fake",
            sharing_enabled=True,
            connection_status=GPUHost.ConnectionStatus.ONLINE,
            last_heartbeat_at=timezone.now(),
        )
        self.gpu = GPUDevice.objects.create(
            host=self.host, gpu_index=0, name="Fake 16 GB", vram_gb=16, is_enabled=True
        )

    def rental(self, *, vram=8):
        return Rental.objects.create(user=self.user, min_vram_gb=vram)

    def test_command_assigns_oldest_eligible_rental_only_once(self):
        first = self.rental()
        second = self.rental()
        call_command("schedule_rentals")
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, Rental.Status.STARTING)
        self.assertEqual(first.assigned_gpu, self.gpu)
        self.assertEqual(second.status, Rental.Status.QUEUED)
        call_command("schedule_rentals")
        second.refresh_from_db()
        self.assertEqual(second.status, Rental.Status.QUEUED)

    def test_ineligible_gpu_keeps_order_queued(self):
        from .services.scheduler import allocate_gpu

        rental = self.rental(vram=24)
        self.assertIsNone(allocate_gpu(rental.pk))
        self.gpu.vram_gb = 24
        self.gpu.is_enabled = False
        self.gpu.save()
        self.assertIsNone(allocate_gpu(rental.pk))
        self.gpu.is_enabled = True
        self.gpu.save()
        self.host.sharing_enabled = False
        self.host.save()
        self.assertIsNone(allocate_gpu(rental.pk))
        self.host.sharing_enabled = True
        self.host.connection_status = GPUHost.ConnectionStatus.OFFLINE
        self.host.save()
        self.assertIsNone(allocate_gpu(rental.pk))
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.QUEUED)

    def test_database_rejects_two_active_rentals_on_same_gpu(self):
        Rental.objects.create(
            user=self.user, assigned_gpu=self.gpu, status=Rental.Status.STARTING
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Rental.objects.create(
                user=self.user, assigned_gpu=self.gpu, status=Rental.Status.READY
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Rental.objects.create(
                user=self.user, assigned_gpu=self.gpu, status=Rental.Status.STOPPING
            )


class ConcurrentAllocationTests(TransactionTestCase):
    def test_two_scheduler_workers_cannot_claim_one_gpu_twice(self):
        from .services.scheduler import allocate_gpu

        user = get_user_model().objects.create_user("concurrent", password="test-pass-123")
        host = GPUHost.objects.create(
            owner=user, name="parallel", sharing_enabled=True,
            connection_status=GPUHost.ConnectionStatus.ONLINE,
            last_heartbeat_at=timezone.now(),
        )
        gpu = GPUDevice.objects.create(
            host=host, gpu_index=0, name="One GPU", vram_gb=16, is_enabled=True
        )
        rental_ids = [Rental.objects.create(user=user).pk for _ in range(2)]

        def run(rental_id):
            close_old_connections()
            try:
                return allocate_gpu(rental_id)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run, rental_ids))
        self.assertEqual(
            Rental.objects.filter(status=Rental.Status.STARTING, assigned_gpu=gpu).count(), 1
        )
        self.assertEqual(Rental.objects.filter(status=Rental.Status.QUEUED).count(), 1)


class ExpiryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("renter", password="test-pass-123")
        self.host = GPUHost.objects.create(
            owner=self.user, name="fake", sharing_enabled=True,
            connection_status=GPUHost.ConnectionStatus.ONLINE,
            last_heartbeat_at=timezone.now(),
        )
        self.gpu = GPUDevice.objects.create(
            host=self.host, gpu_index=0, name="Fake GPU", vram_gb=16, is_enabled=True
        )
        self.tokens = {str(self.host.pk): "test-agent-secret"}

    def agent_post(self, endpoint, data=None):
        return self.client.post(
            reverse(f"gpu_hosts:{endpoint}", args=[self.host.pk]),
            data=json.dumps(data or {}), content_type="application/json", secure=True,
            HTTP_AUTHORIZATION="Bearer test-agent-secret",
        )

    def ready_rental(self):
        rental = Rental.objects.create(
            user=self.user, assigned_gpu=self.gpu, status=Rental.Status.READY,
            started_at=timezone.now() - timedelta(hours=2),
            expires_at=timezone.now() - timedelta(minutes=1),
            runtime_mode="fake",
        )
        rental.container_id = f"fake-rental-{rental.pk}"
        rental.save(update_fields=["container_id"])
        return rental

    def test_expiry_stops_then_releases_gpu_for_next_order(self):
        from gpu_hosts.agent_worker import AgentWorker
        from gpu_hosts.executors import FakeExecutor

        first = self.ready_rental()
        second = Rental.objects.create(user=self.user)
        call_command("reap_rentals")
        first.refresh_from_db()
        self.assertEqual(first.status, Rental.Status.STOPPING)
        call_command("schedule_rentals")
        second.refresh_from_db()
        self.assertEqual(second.status, Rental.Status.QUEUED)

        class Transport:
            def __init__(self, outer):
                self.outer = outer

            def post(self, endpoint, payload):
                response = self.outer.agent_post(endpoint, payload)
                return response.status_code, response.json() if response.content else None

        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.assertEqual(AgentWorker(Transport(self), FakeExecutor()).run_once(), "stop")
        first.refresh_from_db()
        self.assertEqual(first.status, Rental.Status.ENDED)
        self.assertIsNotNone(first.ended_at)
        call_command("schedule_rentals")
        second.refresh_from_db()
        self.assertEqual(second.status, Rental.Status.STARTING)
        self.assertEqual(second.assigned_gpu, self.gpu)

    def test_failed_stop_retains_gpu_and_can_retry(self):
        first = self.ready_rental()
        call_command("reap_rentals")
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            claim = self.agent_post("claim").json()
            self.assertEqual(claim["operation"], "stop")
            self.assertEqual(self.agent_post("report", {
                "rental_id": first.pk, "claim_id": claim["claim_id"],
                "operation": "stop", "success": False, "error": "Docker unavailable",
            }).status_code, 200)
            next_claim = self.agent_post("claim").json()
            self.assertNotEqual(next_claim["claim_id"], claim["claim_id"])
        first.refresh_from_db()
        self.assertEqual(first.status, Rental.Status.STOPPING)
        self.assertIsNone(first.ended_at)
        second = Rental.objects.create(user=self.user)
        call_command("schedule_rentals")
        second.refresh_from_db()
        self.assertEqual(second.status, Rental.Status.QUEUED)

    def test_offline_agent_and_repeated_reap_do_not_release_gpu(self):
        first = self.ready_rental()
        self.host.last_heartbeat_at = timezone.now() - timedelta(hours=1)
        self.host.save(update_fields=["last_heartbeat_at"])
        call_command("reap_rentals")
        call_command("reap_rentals")
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            self.assertEqual(self.agent_post("claim").status_code, 204)
        first.refresh_from_db()
        self.assertEqual(first.status, Rental.Status.STOPPING)
        self.assertIsNone(first.ended_at)


class LabAccessTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("lab-owner", password="test-pass-123")
        self.other = get_user_model().objects.create_user("other-owner", password="test-pass-123")
        self.rental = Rental.objects.create(
            user=self.owner, status=Rental.Status.READY,
            runtime_mode="fake", container_id="fake-rental-1",
            started_at=timezone.now(),
            expires_at=timezone.now() + timedelta(hours=1),
        )
        self.url = reverse("rentals:lab", args=[self.rental.pk])

    def test_owner_sees_simulated_lab_not_an_unauthenticated_jupyter(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "模擬")
        self.assertNotContains(response, "http://", html=False)

    def test_anonymous_and_other_user_cannot_access_lab(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_expired_or_ended_rental_loses_lab_access(self):
        self.client.force_login(self.owner)
        self.rental.expires_at = timezone.now() - timedelta(seconds=1)
        self.rental.save(update_fields=["expires_at"])
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.rental.status = Rental.Status.ENDED
        self.rental.save(update_fields=["status"])
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_real_runtime_has_no_unverified_proxy(self):
        self.client.force_login(self.owner)
        self.rental.runtime_mode = "docker"
        self.rental.save(update_fields=["runtime_mode"])
        self.assertEqual(self.client.get(self.url).status_code, 503)


class SimulatedEndToEndTests(TestCase):
    def test_web_order_to_reclaimed_gpu(self):
        from gpu_hosts.agent_worker import AgentWorker
        from gpu_hosts.executors import FakeExecutor

        user = get_user_model().objects.create_user("end-to-end", password="test-pass-123")
        host = GPUHost.objects.create(owner=user, name="fake-host", sharing_enabled=True)
        gpu = GPUDevice.objects.create(
            host=host, gpu_index=0, name="Fake GPU", vram_gb=16, is_enabled=True
        )
        tokens = {str(host.pk): "end-to-end-token"}

        class Transport:
            def post(self, endpoint, payload):
                response = self_client.post(
                    reverse(f"gpu_hosts:{endpoint}", args=[host.pk]),
                    data=json.dumps(payload), content_type="application/json", secure=True,
                    HTTP_AUTHORIZATION="Bearer end-to-end-token",
                )
                return response.status_code, response.json() if response.content else None

        self_client = self.client
        self.client.force_login(user)
        response = self.client.post(reverse("rentals:create"), {
            "framework": "pytorch", "min_vram_gb": 12, "duration_minutes": 60,
        })
        self.assertEqual(response.status_code, 302)
        rental = Rental.objects.get()
        self.assertEqual(rental.status, Rental.Status.QUEUED)

        with override_settings(GPU_AGENT_TOKENS=tokens):
            transport = Transport()
            transport.post("heartbeat", {})
            call_command("schedule_rentals")
            rental.refresh_from_db()
            self.assertEqual(rental.assigned_gpu, gpu)
            executor = FakeExecutor()
            self.assertEqual(AgentWorker(transport, executor).run_once(), "start")
            rental.refresh_from_db()
            self.assertEqual(rental.status, Rental.Status.READY)
            lab_url = reverse("rentals:lab", args=[rental.pk])
            self.assertEqual(self.client.get(lab_url).status_code, 200)

            Rental.objects.filter(pk=rental.pk).update(
                expires_at=timezone.now() - timedelta(seconds=1)
            )
            self.assertEqual(self.client.get(lab_url).status_code, 404)
            call_command("reap_rentals")
            self.assertEqual(AgentWorker(transport, executor).run_once(), "stop")
            rental.refresh_from_db()
            self.assertEqual(rental.status, Rental.Status.ENDED)
            self.assertIsNotNone(rental.ended_at)
