"""Docker boundary tests: no daemon, GPU, or real containers required."""

from unittest import skipUnless
from unittest.mock import Mock
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
try:
    from docker.errors import APIError, NotFound
    HAS_DOCKER = True
except ImportError:
    HAS_DOCKER = False

from . import executors


@skipUnless(HAS_DOCKER, 'Install requirements-docker.txt for Docker SDK unit tests')
class DockerExecutorTests(SimpleTestCase):
    def setUp(self):
        self.client = Mock()
        self.client.api.base_url = 'http+docker://localnpipe'
        self.client.info.return_value = {'OSType': 'linux'}
        self.client.images.get.return_value = Mock(id='sha256:' + 'a' * 64)
        self.client.containers.get.side_effect = NotFound('missing')
        self.client.containers.list.return_value = []
        self.executor = None

    def make_executor(self):
        cls = getattr(executors, 'DockerExecutor', None)
        self.assertIsNotNone(cls, 'DockerExecutor must exist')
        self.executor = cls(client=self.client, namespace='unit-tests')
        return self.executor

    def owned(self, state='running', **changes):
        attrs = {
            'Name': '/gpu-rent-unit-tests-7',
            'Image': 'sha256:' + 'a' * 64,
            'Config': {'Image': 'sha256:' + 'a' * 64, 'Labels': {
                'gpu-rent.managed': 'true', 'gpu-rent.namespace': 'unit-tests',
                'gpu-rent.rental-id': '7', 'gpu-rent.profile': 'cpu-smoke-v1',
            }},
            'State': {'Status': state, 'Running': state == 'running',
                      'Health': {'Status': 'healthy' if state == 'running' else 'unhealthy'}},
        }
        attrs.update(changes)
        container = Mock(id='c' * 64, attrs=attrs)
        return container

    def test_creates_fixed_cpu_container_with_restricted_configuration(self):
        executor = self.make_executor()
        container = self.owned()
        self.client.containers.create.return_value = container
        result = executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(result.container_id, 'c' * 64)
        self.assertTrue(result.healthy)
        args = self.client.containers.create.call_args.kwargs
        self.assertEqual(args['image'], 'sha256:' + 'a' * 64)
        self.assertEqual(args['name'], 'gpu-rent-unit-tests-7')
        self.assertEqual(args['labels']['gpu-rent.rental-id'], '7')
        for key, expected in {
            'nano_cpus': 500_000_000, 'mem_limit': 268_435_456,
            'memswap_limit': 268_435_456, 'pids_limit': 64,
            'user': '65532:65532', 'read_only': True, 'privileged': False,
            'cap_drop': ['ALL'], 'security_opt': ['no-new-privileges:true'],
            'network_mode': 'none', 'runtime': 'runc', 'auto_remove': False,
            'restart_policy': {'Name': 'no'},
        }.items():
            with self.subTest(key=key):
                self.assertEqual(args[key], expected)
        for forbidden in ('ports', 'volumes', 'mounts', 'devices', 'device_requests', 'cap_add'):
            self.assertNotIn(forbidden, args)
        self.assertEqual(args['entrypoint'], ['python', '/app/health_server.py'])
        self.assertEqual(args['command'], [])

    @override_settings(GPU_ALLOWED_IMAGES={'pytorch': 'evil/root:latest'})
    def test_fake_image_setting_cannot_override_docker_allowlist(self):
        executor = self.make_executor()
        self.client.containers.create.return_value = self.owned()
        executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.client.images.get.assert_called_with('gpu-rent/cpu-smoke:1')

    def test_unknown_framework_and_untrusted_runtime_arguments_are_rejected(self):
        executor = self.make_executor()
        with self.assertRaises(executors.ImageNotAllowed):
            executor.start(rental_id=7, framework='evil/root', gpu_index=0)
        with self.assertRaises(TypeError):
            executor.start(rental_id=7, framework='pytorch', gpu_index=0, privileged=True)
        self.client.containers.create.assert_not_called()

    def test_invalid_identifiers_fail_before_docker_calls(self):
        executor = self.make_executor()
        for rental_id in (True, 0, -1, '7', '../7'):
            with self.subTest(rental_id=rental_id), self.assertRaises(ValueError):
                executor.start(rental_id=rental_id, framework='pytorch', gpu_index=0)
        self.client.containers.create.assert_not_called()

    def test_remote_daemon_and_windows_containers_are_rejected(self):
        cls = getattr(executors, 'DockerExecutor', None)
        self.assertIsNotNone(cls)
        self.client.api.base_url = 'https://remote.example:2376'
        with self.assertRaises(ValueError):
            cls(client=self.client, namespace='unit-tests')
        self.client.api.base_url = 'http+docker://localnpipe'
        self.client.info.return_value = {'OSType': 'windows'}
        with self.assertRaises(ValueError):
            cls(client=self.client, namespace='unit-tests')
        with self.assertRaises(ValueError):
            cls(client=self.client, namespace='../unsafe')

    def test_remote_environment_is_rejected_before_sdk_connects(self):
        cls = getattr(executors, 'DockerExecutor', None)
        self.assertIsNotNone(cls)
        with patch.dict('os.environ', {'DOCKER_HOST': 'tcp://remote.example:2375'}), patch('docker.from_env') as connect:
            with self.assertRaises(ValueError):
                cls(namespace='unit-tests')
            connect.assert_not_called()

    def test_existing_running_container_is_reused_across_executor_instances(self):
        container = self.owned()
        self.client.containers.get.side_effect = None
        self.client.containers.get.return_value = container
        executor = self.make_executor()
        first = executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        second = self.make_executor().start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(first.container_id, second.container_id)
        self.client.containers.create.assert_not_called()
        container.start.assert_not_called()

    def test_create_name_conflict_recovers_winner_without_starting_it_again(self):
        executor = self.make_executor()
        container = self.owned()
        self.client.containers.get.side_effect = [NotFound('missing'), container]
        response = Mock(status_code=409)
        self.client.containers.create.side_effect = APIError('Conflict', response=response)
        result = executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(result.container_id, 'c' * 64)
        container.start.assert_not_called()

    def test_create_response_lost_recovers_id_for_cleanup_without_second_create(self):
        executor = self.make_executor()
        container = self.owned('created')
        self.client.containers.get.side_effect = [NotFound('missing'), container]
        self.client.containers.create.side_effect = TimeoutError('lost create response')
        with self.assertRaises(RuntimeError) as error:
            executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(error.exception.container_id, 'c' * 64)
        self.assertEqual(self.client.containers.create.call_count, 1)

    def test_start_failure_preserves_container_id_and_never_removes(self):
        executor = self.make_executor()
        container = self.owned('created')
        self.client.containers.create.return_value = container
        container.start.side_effect = APIError('daemon start failure')
        with self.assertRaises(RuntimeError) as error:
            executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(error.exception.container_id, 'c' * 64)
        container.remove.assert_not_called()

    def test_exited_container_cannot_be_restarted_by_repeated_start(self):
        executor = self.make_executor()
        container = self.owned('exited')
        self.client.containers.get.side_effect = None
        self.client.containers.get.return_value = container
        with self.assertRaises(RuntimeError):
            executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        container.start.assert_not_called()
        self.client.containers.create.assert_not_called()

    def test_wrong_rental_namespace_or_manager_label_cannot_be_read_or_stopped(self):
        executor = self.make_executor()
        for label, value in (('gpu-rent.rental-id', '8'),
                             ('gpu-rent.namespace', 'other'), ('gpu-rent.managed', 'false')):
            with self.subTest(label=label):
                container = self.owned()
                container.attrs['Config']['Labels'][label] = value
                self.client.containers.get.side_effect = None
                self.client.containers.get.return_value = container
                for method in (executor.status, executor.stop):
                    with self.assertRaises(executors.ContainerNotOwned):
                        method(7, container.id)
                container.stop.assert_not_called()

    def test_short_ids_and_container_names_are_rejected_as_explicit_ids(self):
        executor = self.make_executor()
        for bad_id in ('abc', 'gpu-rent-unit-tests-7', 'fake-rental-7', 0, False, None):
            with self.assertRaises(ValueError):
                executor.stop(7, bad_id)

    def test_unhealthy_running_container_is_not_considered_stopped(self):
        executor = self.make_executor()
        container = self.owned()
        container.attrs['State']['Health']['Status'] = 'unhealthy'
        self.client.containers.get.side_effect = None
        self.client.containers.get.return_value = container
        self.assertFalse(executor.status(7, container.id).healthy)
        with self.assertRaises(RuntimeError):
            executor.stop(7, container.id)

    def test_stop_verifies_terminal_state_and_is_idempotent(self):
        executor = self.make_executor()
        container = self.owned()
        self.client.containers.get.side_effect = None
        self.client.containers.get.return_value = container
        def stopped(**kwargs):
            container.attrs['State'] = {'Status': 'exited', 'Running': False}
        container.stop.side_effect = stopped
        executor.stop(7, container.id)
        executor.stop(7, container.id)
        self.assertFalse(executor.status(7, container.id).healthy)
        self.assertEqual(container.stop.call_count, 1)
        container.remove.assert_not_called()

    def test_stop_api_failure_is_not_success(self):
        executor = self.make_executor()
        container = self.owned()
        self.client.containers.get.side_effect = None
        self.client.containers.get.return_value = container
        container.stop.side_effect = APIError('cannot stop')
        with self.assertRaises(RuntimeError):
            executor.stop(7, container.id)

    def test_blank_id_recovers_by_owned_name_for_uncertain_start_cleanup(self):
        executor = self.make_executor()
        container = self.owned('created')
        self.client.containers.get.side_effect = None
        self.client.containers.get.return_value = container
        executor.stop(7, '')
        self.assertFalse(executor.status(7, '').healthy)
        self.client.containers.get.assert_called_with('gpu-rent-unit-tests-7')

    def test_missing_container_is_stopped_only_after_owned_label_search(self):
        executor = self.make_executor()
        executor.stop(7, '')
        self.assertFalse(executor.status(7, '').healthy)
        self.assertTrue(self.client.containers.list.called)
        self.assertTrue(self.client.containers.list.call_args.kwargs['all'])

    def test_missing_name_with_other_owned_container_fails_closed(self):
        executor = self.make_executor()
        self.client.containers.list.return_value = [self.owned()]
        with self.assertRaises(RuntimeError):
            executor.stop(7, '')

    def test_health_timeout_preserves_id_for_cleanup(self):
        executor = self.make_executor()
        executor.startup_seconds = 0
        self.client.containers.create.return_value = self.owned('created')
        with self.assertRaises(RuntimeError) as error:
            executor.start(rental_id=7, framework='pytorch', gpu_index=0)
        self.assertEqual(error.exception.container_id, 'c' * 64)

    def test_daemon_unavailable_during_missing_lookup_is_not_stop_confirmation(self):
        executor = self.make_executor()
        self.client.containers.list.side_effect = APIError('daemon unavailable')
        with self.assertRaises(APIError):
            executor.stop(7, '')
