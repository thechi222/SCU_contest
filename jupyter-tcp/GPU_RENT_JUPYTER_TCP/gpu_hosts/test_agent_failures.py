"""Report rejection / ambiguous-result regressions, independent of Docker SDK."""

import io
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase, TestCase, override_settings

from .agent_worker import AgentTransportError, AgentWorker, HTTPAgentTransport
from .executors import ContainerStartError, FakeExecutor
from .tests import AgentApiFixture
from rentals.models import Rental


class HTTPTransportTests(SimpleTestCase):
    def test_http_rejection_reaches_worker_as_status_instead_of_bypassing_cleanup(self):
        transport = HTTPAgentTransport('http://127.0.0.1:8000', 1, 'test-token')
        transport.opener = Mock()
        transport.opener.open.side_effect = HTTPError(
            'http://127.0.0.1:8000/report', 400, 'Bad Request', {},
            io.BytesIO(b'{"error":"runtime rejected"}'),
        )
        self.assertEqual(transport.post('report', {}), (400, {'error': 'runtime rejected'}))

    def test_non_json_http_rejection_still_returns_status(self):
        transport = HTTPAgentTransport('http://localhost:8000', 1, 'test-token')
        transport.opener = Mock()
        transport.opener.open.side_effect = HTTPError(
            'http://localhost:8000/report', 403, 'Forbidden', {}, io.BytesIO(b'<html>403</html>'),
        )
        self.assertEqual(transport.post('report', {}), (403, None))

    def test_network_error_remains_ambiguous(self):
        transport = HTTPAgentTransport('http://localhost:8000', 1, 'test-token')
        transport.opener = Mock()
        transport.opener.open.side_effect = URLError('reply lost')
        with self.assertRaises(URLError):
            transport.post('report', {})


class AgentFailureTests(AgentApiFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.rental = Rental.objects.create(
            user=self.owner, assigned_gpu=self.gpu, status=Rental.Status.STARTING,
        )

    def transport(self):
        outer = self
        class Transport:
            def post(self, endpoint, payload):
                response = outer.post(endpoint, payload)
                return response.status_code, response.json() if response.content else None
        return Transport()

    @override_settings(GPU_ENABLE_DOCKER_REPORTS=False)
    def test_rejected_docker_ready_confirms_stop_and_reports_failed_without_relaxing_gate(self):
        class DockerLikeFake(FakeExecutor):
            mode = 'docker'
        executor = DockerLikeFake()
        with override_settings(GPU_AGENT_TOKENS=self.tokens), self.assertRaises(AgentTransportError):
            AgentWorker(self.transport(), executor).run_once()
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, Rental.Status.FAILED)
        self.assertIsNone(self.rental.started_at)
        self.assertIsNotNone(self.rental.ended_at)
        self.assertFalse(executor.status(self.rental.pk, f'fake-rental-{self.rental.pk}').healthy)

    @override_settings(GPU_ENABLE_DOCKER_REPORTS=False)
    def test_rejected_docker_ready_with_failed_stop_keeps_gpu_reserved_and_id_for_retry(self):
        class DockerLikeFake(FakeExecutor):
            mode = 'docker'
        executor = DockerLikeFake(fail_stop=True)
        with override_settings(GPU_AGENT_TOKENS=self.tokens), self.assertRaises(AgentTransportError):
            AgentWorker(self.transport(), executor).run_once()
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, Rental.Status.STOPPING)
        self.assertIsNone(self.rental.ended_at)
        self.assertEqual(self.rental.container_id, f'fake-rental-{self.rental.pk}')
        self.assertIsNone(self.rental.agent_claim_id)

    def test_start_exception_preserves_owned_id_and_stops_before_releasing(self):
        class PartialStart(FakeExecutor):
            def start(self, *, rental_id, framework, gpu_index):
                raise ContainerStartError('start failed', container_id=f'fake-rental-{rental_id}')
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            AgentWorker(self.transport(), PartialStart()).run_once()
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, Rental.Status.FAILED)
        self.assertIsNotNone(self.rental.ended_at)

    def test_start_exception_and_failed_stop_keeps_owned_id_for_next_stop_claim(self):
        class PartialStart(FakeExecutor):
            def start(self, *, rental_id, framework, gpu_index):
                raise ContainerStartError('start failed', container_id=f'fake-rental-{rental_id}')
        with override_settings(GPU_AGENT_TOKENS=self.tokens):
            AgentWorker(self.transport(), PartialStart(fail_stop=True)).run_once()
            next_job = self.post('claim').json()
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, Rental.Status.STOPPING)
        self.assertEqual(next_job['container_id'], f'fake-rental-{self.rental.pk}')
        self.assertEqual(next_job['operation'], 'stop')

    def test_lost_report_reply_does_not_assume_rejection_or_stop_a_possibly_ready_rental(self):
        class LostReply:
            def __init__(self, real):
                self.real = real
            def post(self, endpoint, payload):
                result = self.real.post(endpoint, payload)
                if endpoint == 'report':
                    raise URLError('successful report response was lost')
                return result
        executor = FakeExecutor()
        with override_settings(GPU_AGENT_TOKENS=self.tokens), self.assertRaises(URLError):
            AgentWorker(LostReply(self.transport()), executor).run_once()
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, Rental.Status.READY)
        self.assertTrue(executor.status(self.rental.pk, f'fake-rental-{self.rental.pk}').healthy)

    def test_server_error_report_is_ambiguous_and_keeps_container_and_reservation(self):
        class ServerError:
            def __init__(self, real):
                self.real = real
            def post(self, endpoint, payload):
                return (503, None) if endpoint == 'report' else self.real.post(endpoint, payload)
        executor = FakeExecutor()
        with override_settings(GPU_AGENT_TOKENS=self.tokens), self.assertRaises(AgentTransportError):
            AgentWorker(ServerError(self.transport()), executor).run_once()
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, Rental.Status.STARTING)
        self.assertTrue(executor.status(self.rental.pk, f'fake-rental-{self.rental.pk}').healthy)
