"""Opt-in real Linux Docker tests. Never remove a container or volume.

Build docker/cpu-smoke first. Set GPU_RUN_DOCKER_TESTS=1 to run; an opted-in
test FAILS if Docker/image is unavailable. Each test uses a fresh namespace
and only stops containers it creates in that namespace. Stopped containers
are intentionally retained for inspection.
"""

import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, tag
from django.urls import reverse
import json

from rentals.models import Rental
from .agent_worker import AgentTransportError, AgentWorker
from .executors import ContainerNotOwned, DockerExecutor
from .models import GPUDevice, GPUHost
from .services import record_heartbeat
from rentals.services.scheduler import schedule_queued_rentals


@tag('docker')
@skipUnless(os.environ.get('GPU_RUN_DOCKER_TESTS') == '1', 'Opt in with GPU_RUN_DOCKER_TESTS=1')
class DockerIntegrationTests(TestCase):
    def setUp(self):
        self.namespace = 'it-' + uuid.uuid4().hex
        self.executor = DockerExecutor(namespace=self.namespace)
        self.addCleanup(self.executor.close)
        self.assertEqual(self.executor.client.containers.list(
            all=True, filters={'label': f'gpu-rent.namespace={self.namespace}'},
        ), [])
        self.rental_id = 7
        self.addCleanup(self.stop_own_test_container)

    def stop_own_test_container(self):
        # UUID namespace was checked empty before the test. Never prune/remove.
        self.executor.stop(self.rental_id, '')
        containers = self.executor.client.containers.list(
            all=True, filters={'label': f'gpu-rent.namespace={self.namespace}'},
        )
        for container in containers:
            print(f'Retained stopped test container: {container.id} ({self.namespace})')

    def test_real_cpu_lifecycle_limits_isolation_ownership_and_idempotency(self):
        result = self.executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertTrue(result.healthy)
        container = self.executor.client.containers.get(result.container_id)
        attrs = container.attrs
        config = attrs['HostConfig']
        self.assertEqual(config['NanoCpus'], 500_000_000)
        self.assertEqual(config['Memory'], 268_435_456)
        self.assertEqual(config['MemorySwap'], 268_435_456)
        self.assertEqual(config['PidsLimit'], 64)
        self.assertTrue(config['ReadonlyRootfs'])
        self.assertFalse(config['Privileged'])
        self.assertEqual(config['CapDrop'], ['ALL'])
        self.assertIn('no-new-privileges:true', config['SecurityOpt'])
        self.assertEqual(config['NetworkMode'], 'none')
        self.assertEqual(config['Runtime'], 'runc')
        self.assertFalse(config.get('PortBindings'))
        self.assertFalse(config.get('Binds'))
        self.assertFalse(config.get('Devices'))
        self.assertFalse(config.get('DeviceRequests'))
        self.assertFalse(attrs.get('Mounts'))
        self.assertEqual(attrs['Config']['User'], '65532:65532')
        self.assertEqual(config['RestartPolicy']['Name'], 'no')
        probe = container.exec_run(['python', '-c',
            "import os,json,urllib.request; "
            "print(json.dumps({'uid':os.getuid(),'health':json.loads(urllib.request.urlopen('http://127.0.0.1:8080/health').read())}))"])
        self.assertEqual(probe.exit_code, 0)
        self.assertEqual(json.loads(probe.output), {
            'uid': 65532, 'health': {'status': 'ok', 'runtime': 'cpu-smoke'},
        })
        reloaded = DockerExecutor(namespace=self.namespace)
        self.addCleanup(reloaded.close)
        again = reloaded.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(again.container_id, result.container_id)
        with self.assertRaises(ContainerNotOwned):
            reloaded.stop(8, result.container_id)
        self.assertTrue(reloaded.status(7, result.container_id).healthy)
        reloaded.stop(7, result.container_id)
        reloaded.stop(7, result.container_id)
        self.assertFalse(reloaded.status(7, result.container_id).healthy)
        # No automatic deletion: inspect must still succeed after stop.
        self.assertEqual(reloaded.client.containers.get(result.container_id).status, 'exited')

    def prepare_worker(self):
        user = get_user_model().objects.create_user('docker-integration-user')
        host = GPUHost.objects.create(owner=user, name='isolated-test-host', sharing_enabled=True)
        gpu = GPUDevice.objects.create(host=host, gpu_index=0, name='CPU placeholder',
                                       vram_gb=16, is_enabled=True)
        self.client.force_login(user)
        response = self.client.post(reverse('rentals:create'), {
            'framework': 'pytorch', 'min_vram_gb': 8, 'duration_minutes': 60,
        })
        self.assertEqual(response.status_code, 302)
        rental = Rental.objects.get(user=user)
        self.assertEqual(rental.status, Rental.Status.QUEUED)
        record_heartbeat(host)
        self.assertEqual(schedule_queued_rentals(), 1)
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.STARTING)
        self.assertEqual(rental.assigned_gpu_id, gpu.pk)
        self.rental_id = rental.pk
        outer = self
        class Transport:
            def post(self, endpoint, payload):
                response = outer.client.post(
                    reverse(f'gpu_hosts:{endpoint}', args=[host.pk]),
                    data=json.dumps(payload), content_type='application/json', secure=True,
                    HTTP_AUTHORIZATION='Bearer integration-token',
                )
                return response.status_code, response.json() if response.content else None
        return rental, Transport(), {str(host.pk): 'integration-token'}

    @override_settings(GPU_ENABLE_DOCKER_REPORTS=False)
    def test_real_worker_docker_ready_rejected_then_stopped_and_failed(self):
        rental, transport, tokens = self.prepare_worker()
        with override_settings(GPU_AGENT_TOKENS=tokens), self.assertRaises(AgentTransportError):
            AgentWorker(transport, self.executor).run_once()
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.FAILED)
        self.assertIsNone(rental.started_at)
        self.assertIsNotNone(rental.ended_at)
        self.assertFalse(self.executor.status(rental.pk, '').healthy)

    @override_settings(GPU_ENABLE_DOCKER_REPORTS=False)
    def test_real_container_stop_failure_keeps_reservation_until_next_worker_stops_it(self):
        rental, transport, tokens = self.prepare_worker()
        with override_settings(GPU_AGENT_TOKENS=tokens):
            # Only the external stop boundary fails; real create/health/HTTP
            # state transitions and retry termination still exercise Docker.
            with patch.object(self.executor, 'stop', side_effect=RuntimeError('injected stop failure')):
                with self.assertRaises(AgentTransportError):
                    AgentWorker(transport, self.executor).run_once()
            rental.refresh_from_db()
            self.assertEqual(rental.status, Rental.Status.STOPPING)
            self.assertIsNone(rental.ended_at)
            self.assertTrue(self.executor.status(rental.pk, rental.container_id).healthy)
            self.assertEqual(AgentWorker(transport, self.executor).run_once(), 'stop')
        rental.refresh_from_db()
        self.assertEqual(rental.status, Rental.Status.FAILED)
        self.assertIsNotNone(rental.ended_at)
        self.assertFalse(self.executor.status(rental.pk, rental.container_id).healthy)
