"""Administrative fault injection, restricted to the marked local test account."""
import json
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from rentals.models import Rental
from tools.jupyter_support import load_jupyter_run


class Command(BaseCommand):
    def add_arguments(self,parser): parser.add_argument('--rental-id',type=int,required=True)
    def handle(self,*args,**options):
        identity=load_jupyter_run(settings.JUPYTER_RUN_DIR)
        if Path(settings.DATABASES['default']['NAME'])!=identity['database']:
            raise CommandError('A marked disposable E2E database is required')
        user=json.loads((settings.GPU_JUPYTER_SECRETS_DIR/'test-account.json').read_text())['username']
        count=Rental.objects.filter(pk=options['rental_id'],framework='jupyter_cpu',user__username=user,
            status='ready',notebook_runtime__namespace=identity['namespace']).update(expires_at=timezone.now())
        if count!=1: raise CommandError('Only a ready rental owned by this test account can expire')
        self.stdout.write('Test rental expired; Agent must still confirm Docker stop')
