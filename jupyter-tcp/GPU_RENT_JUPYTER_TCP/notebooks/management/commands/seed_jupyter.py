"""Seed only a fresh marked test database; never reset existing accounts/rentals."""
import json
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from gpu_hosts.models import GPUHost,GPUDevice
from gpu_hosts.jupyter_profile import load_profile
from gpu_hosts.workspace_store import write_private
from rentals.models import Rental
from notebooks.models import HostRuntimePolicy
from tools.jupyter_support import load_jupyter_run


class Command(BaseCommand):
    def handle(self,*args,**options):
        identity=load_jupyter_run(settings.JUPYTER_RUN_DIR)
        if Path(settings.DATABASES['default']['NAME'])!=identity['database']:
            raise CommandError('Seed requires the explicitly marked new installation database')
        marker=identity['directory']/'.seeded.json'
        if marker.exists():
            value=json.loads(marker.read_text())
            if (value.get('namespace')!=identity['namespace']
                    or not GPUHost.objects.filter(pk=1,name='CPU Jupyter local test').exists()):
                raise CommandError('Seed identity differs; manual investigation required')
            return
        if Rental.objects.exists() or GPUHost.objects.exists() or get_user_model().objects.exists():
            raise CommandError('Refusing to seed a database that already contains user data')
        try:
            profile=load_profile()
            key_path=Path(settings.GPU_JUPYTER_SECRETS_DIR) if hasattr(settings,'GPU_JUPYTER_SECRETS_DIR') else Path('/secrets')
            account=json.loads((key_path/'test-account.json').read_text())
            if set(account)!={'username','password'} or len(account['password'])<40:
                raise ValueError('Invalid test account')
        except (OSError,ValueError,TypeError,KeyError) as exc:
            raise CommandError('Reviewed profile and private test account are required') from exc
        with transaction.atomic():
            user=get_user_model().objects.create_user(account['username'],password=account['password'])
            host=GPUHost.objects.create(id=1,owner=user,name='CPU Jupyter local test',sharing_enabled=True,
                                       connection_status='offline')
            GPUDevice.objects.create(host=host,gpu_index=0,name='CPU placeholder (no NVIDIA)',vram_gb=16,is_enabled=True)
            HostRuntimePolicy.objects.create(host=host,enabled=False,namespace=identity['namespace'],
                image_id=profile['image_id'],source_sha256=profile['source_sha256'])
        write_private(marker,json.dumps({'namespace':identity['namespace'],'host_id':1,'user_id':user.pk}).encode())
