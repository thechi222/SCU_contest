import os

from django.core.management.base import BaseCommand, CommandError

from gpu_hosts.agent_worker import AgentWorker, HTTPAgentTransport
from gpu_hosts.executors import FakeExecutor


class Command(BaseCommand):
    help = "Poll the local Agent API once with a simulated container executor."

    def add_arguments(self, parser):
        parser.add_argument("--host-id", type=int, required=True)
        parser.add_argument("--base-url", required=True)

    def handle(self, *args, **options):
        token = os.environ.get("GPU_AGENT_TOKEN")
        if not token:
            raise CommandError("Set GPU_AGENT_TOKEN in the environment")
        transport = HTTPAgentTransport(options["base_url"], options["host_id"], token)
        operation = AgentWorker(transport, FakeExecutor()).run_once()
        self.stdout.write(operation or "No job")
