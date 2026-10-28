import os

from django.core.management.base import BaseCommand, CommandError

from gpu_hosts.agent_worker import AgentWorker, HTTPAgentTransport
from gpu_hosts.executors import DockerExecutor


class Command(BaseCommand):
    help = ('Poll once with the local CPU Docker executor. Docker ready remains '
            'disabled; a rejected start is stopped and reported as failed.')

    def add_arguments(self, parser):
        parser.add_argument('--host-id', type=int, required=True)
        parser.add_argument('--base-url', required=True)

    def handle(self, *args, **options):
        token = os.environ.get('GPU_AGENT_TOKEN')
        if not token:
            raise CommandError('Set GPU_AGENT_TOKEN in the environment')
        executor = None
        try:
            transport = HTTPAgentTransport(options['base_url'], options['host_id'], token)
            executor = DockerExecutor()
            operation = AgentWorker(transport, executor).run_once()
            self.stdout.write(operation or 'No job')
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        finally:
            if executor is not None:
                executor.close()
