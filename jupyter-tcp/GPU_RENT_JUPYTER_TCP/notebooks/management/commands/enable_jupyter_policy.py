"""Explicit administrative activation; all guards still apply on each start/report."""
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from datetime import timedelta
from notebooks.models import HostRuntimePolicy
from gpu_hosts.jupyter_profile import load_profile


class Command(BaseCommand):
    def handle(self,*args,**options):
        profile=load_profile()
        policy=HostRuntimePolicy.objects.filter(host_id=1,namespace=settings.GPU_DOCKER_NAMESPACE,
            watchdog_seen_at__gte=timezone.now()-timedelta(seconds=10),
            image_id=profile['image_id'],source_sha256=profile['source_sha256']).first()
        if policy is None:
            raise CommandError('Matching reviewed image and separate live watchdog are required')
        policy.enabled=True; policy.save(update_fields=['enabled'])
        self.stdout.write('Jupyter CPU policy enabled for this marked installation only')
