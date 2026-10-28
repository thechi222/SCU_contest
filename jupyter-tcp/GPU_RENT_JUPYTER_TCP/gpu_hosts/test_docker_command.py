import io
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase


class DockerCommandTests(SimpleTestCase):
    def test_token_required_before_connecting_to_docker(self):
        with patch.dict('os.environ', {'GPU_AGENT_TOKEN': ''}):
            with self.assertRaisesMessage(CommandError, 'GPU_AGENT_TOKEN'):
                call_command('run_docker_agent', host_id=1, base_url='http://127.0.0.1:8000')

    def test_one_poll_uses_docker_and_closes_client(self):
        with patch.dict('os.environ', {'GPU_AGENT_TOKEN': 'test-token'}), patch(
            'gpu_hosts.management.commands.run_docker_agent.DockerExecutor'
        ) as executor, patch('gpu_hosts.management.commands.run_docker_agent.AgentWorker') as worker:
            worker.return_value.run_once.return_value = 'stop'
            output = io.StringIO()
            call_command('run_docker_agent', host_id=1, base_url='http://127.0.0.1:8000', stdout=output)
            self.assertEqual(worker.call_args.args[1], executor.return_value)
            executor.return_value.close.assert_called_once_with()
            self.assertIn('stop', output.getvalue())

    def test_http_transport_validation_runs_before_docker_preflight(self):
        with patch.dict('os.environ', {'GPU_AGENT_TOKEN': 'test-token'}), patch(
            'gpu_hosts.management.commands.run_docker_agent.DockerExecutor'
        ) as executor:
            with self.assertRaises(CommandError):
                call_command('run_docker_agent', host_id=1, base_url='http://untrusted.example')
            executor.assert_not_called()
