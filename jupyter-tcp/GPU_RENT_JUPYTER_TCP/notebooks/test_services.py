"""Opt-in central API regressions. No Docker client in this Django process."""
import base64
import importlib
import importlib.util
import json
import time
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from unittest import skipUnless

from gpu_hosts.models import GPUDevice, GPUHost
from rentals.models import Rental


@skipUnless(apps.is_installed('notebooks'), 'Run with config.jupyter_test_settings')
class NotebookServiceTests(TestCase):
    def test_early_quota_stop_revokes_before_stop_claim_and_keeps_device_reserved(self):
        job=self.claim()
        self.assertEqual(self.post('report',self.start_report(job)).status_code,200)
        result=self.post('stop-request',{'runtime_id':job['runtime_id'],'error':'QUOTA_EXCEEDED'})
        self.assertEqual(result.status_code,200)
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status,'stopping')
        self.assertEqual(self.rental.assigned_gpu,self.device)
        self.assertEqual(self.rental.last_error,'QUOTA_EXCEEDED')
        runtime=self.models.NotebookRuntime.objects.get(rental=self.rental)
        self.assertIsNotNone(runtime.revoked_at)
        stop_claim=result.json()['claim_id']
        self.assertNotEqual(stop_claim,job['claim_id'])
        failed=self.post('report',{'rental_id':self.rental.pk,'claim_id':stop_claim,
            'operation':'stop','success':False,'error':'STOP_FAILED'})
        self.assertEqual(failed.json()['status'],'stopping')

    def test_seed_refuses_a_database_that_already_contains_rentals(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        self.assertIsNotNone(importlib.util.find_spec('notebooks.management.commands.seed_jupyter'))
        with self.assertRaises(CommandError): call_command('seed_jupyter')
    def test_agent_token_cannot_forge_watchdog_freshness(self):
        self.assertEqual(self.post('watchdog').status_code,403)
        with override_settings(GPU_WATCHDOG_TOKENS={str(self.host.pk):'separate-watchdog-token'}):
            result = self.client.post(f'/notebooks/agent/hosts/{self.host.pk}/watchdog/',
                data='{}',content_type='application/json',secure=True,
                HTTP_AUTHORIZATION='Bearer separate-watchdog-token')
        self.assertEqual(result.status_code,200)

    def test_cpu_form_and_scheduler_require_explicit_host_policy(self):
        self.device.is_enabled = True; self.device.save()
        from rentals.forms import RentalCreateForm
        from rentals.services.scheduler import find_candidate_gpus
        self.assertIn('jupyter_cpu',dict(RentalCreateForm().fields['framework'].choices))
        self.policy.enabled = False; self.policy.save()
        self.assertEqual(list(find_candidate_gpus(self.rental)),[])
        self.policy.enabled = True; self.policy.save()
        self.assertEqual(list(find_candidate_gpus(self.rental)),[self.device])

    def test_effective_root_uid_in_kernel_proof_cannot_pass(self):
        job = self.claim()
        self.probe.return_value['security'] = self.security() | {'euid':0}
        self.assertEqual(self.post('report',self.start_report(job)).status_code,400)

    def test_workspace_key_and_final_slot_are_reserved_before_docker_start(self):
        from .services import secret_for
        job = self.claim()
        value = {'runtime_id':job['runtime_id'],
                 'workspace_key':base64.urlsafe_b64encode(b'k'*32).decode().rstrip('=')}
        self.assertEqual(self.post('reserve',value).status_code,200)
        runtime = self.models.NotebookRuntime.objects.get(rental=self.rental)
        self.assertEqual(secret_for(runtime,'workspace'),b'k'*32)
        self.assertEqual(self.post('reserve',value).status_code,200)
        value['workspace_key'] = base64.urlsafe_b64encode(b'z'*32).decode().rstrip('=')
        self.assertEqual(self.post('reserve',value).status_code,409)

    def test_encrypted_upload_is_owner_downloadable_after_end_and_sequence_is_immutable(self):
        import hashlib, io, tarfile, zipfile
        from gpu_hosts.workspace_store import seal
        job = self.claim()
        key = b'k'*32
        self.assertEqual(self.post('reserve',{'runtime_id':job['runtime_id'],
            'workspace_key':base64.urlsafe_b64encode(key).decode().rstrip('=')}).status_code,200)
        buffer=io.BytesIO()
        with tarfile.open(fileobj=buffer,mode='w') as archive:
            member=tarfile.TarInfo('workspace/lesson.txt'); member.size=6
            archive.addfile(member,io.BytesIO(b'Python'))
        encrypted=seal(key,buffer.getvalue(),
            f'checkpoint-v1:{self.policy.namespace}:{job["runtime_id"]}:1'.encode())
        url=f'/notebooks/agent/hosts/{self.host.pk}/checkpoint/{job["runtime_id"]}/1/'
        def upload(payload):
            return self.client.post(url,data=payload,content_type='application/octet-stream',secure=True,
                HTTP_AUTHORIZATION='Bearer host-test-token',HTTP_X_CHECKPOINT_SHA256=hashlib.sha256(payload).hexdigest(),
                HTTP_X_CHECKPOINT_FINAL='1')
        self.assertEqual(upload(encrypted).status_code,200)
        self.assertEqual(upload(encrypted).status_code,200)
        from .workspaces import store_for
        runtime=self.models.NotebookRuntime.objects.get(rental=self.rental)
        self.assertEqual((store_for(runtime)._directory(runtime.pk.hex)/'.reservation').read_bytes(),b'0')
        self.rental.status='ended'; self.rental.save()
        self.client.force_login(self.owner)
        result=self.client.get(f'/notebooks/rentals/{self.rental.pk}/download/',secure=True)
        self.assertEqual(result.status_code,200)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(result.content)).read('lesson.txt'),b'Python')
        self.assertIn('attachment',result['Content-Disposition'])
        self.client.logout()
        self.assertEqual(self.client.get(f'/notebooks/rentals/{self.rental.pk}/download/',secure=True).status_code,302)

    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('notebooks.models'), 'Runtime models must exist')
        self.assertIsNotNone(importlib.util.find_spec('notebooks.services'), 'Narrow Jupyter gate must exist')
        self.models = importlib.import_module('notebooks.models')
        self.owner = get_user_model().objects.create_user('notebook-owner', password='test-pass-123')
        self.host = GPUHost.objects.create(owner=self.owner, name='cpu', sharing_enabled=True,
            connection_status='online', last_heartbeat_at=timezone.now())
        self.device = GPUDevice.objects.create(host=self.host, gpu_index=0, name='CPU placeholder', vram_gb=16)
        self.policy = self.models.HostRuntimePolicy.objects.create(host=self.host,
            enabled=True, namespace=settings.GPU_DOCKER_NAMESPACE,
            image_id='sha256:' + 'a' * 64, source_sha256='b' * 64,
            watchdog_seen_at=timezone.now())
        self.rental = Rental.objects.create(user=self.owner, assigned_gpu=self.device,
            framework='jupyter_cpu', status='starting', duration_minutes=60)
        self.tokens = {str(self.host.pk): 'host-test-token'}
        self.override = override_settings(GPU_AGENT_TOKENS=self.tokens)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.manifest = patch('notebooks.services.load_profile', return_value={
            'profile': 'jupyter-cpu-v1', 'image_id': self.policy.image_id,
            'source_sha256': self.policy.source_sha256})
        self.manifest.start()
        self.addCleanup(self.manifest.stop)
        self.kernel = patch('notebooks.services.verify_python_kernel', new_callable=AsyncMock)
        self.probe = self.kernel.start()
        self.addCleanup(self.kernel.stop)
        self.probe.return_value = {'python_executed': True, 'file_roundtrip': True,
            'nonce_sha256': '1' * 64, 'security': self.security()}

    @staticmethod
    def security():
        return {'uid':65532, 'gid':65532, 'euid':65532, 'egid':65532, 'Seccomp':2, 'NoNewPrivs':1,
                'CapEff':0, 'CapPrm':0, 'CapBnd':0, 'CapAmb':0,
                'workspace_bytes':67108864, 'workspace_inodes':8192,
                'workspace_uid':65532, 'workspace_mode':448,
                'no_default_route':True, 'egress_denied':True}

    def post(self, endpoint, value=None):
        return self.client.post(f'/notebooks/agent/hosts/{self.host.pk}/{endpoint}/',
            data=json.dumps(value or {}), content_type='application/json', secure=True,
            HTTP_AUTHORIZATION='Bearer host-test-token')

    def claim(self):
        response = self.post('claim')
        self.assertEqual(response.status_code, 200)
        return response.json()

    def start_report(self, job):
        return {'rental_id':self.rental.pk, 'claim_id':job['claim_id'], 'operation':'start',
            'success':True, 'healthy':True, 'runtime_mode':'jupyter-cpu-v1',
            'runtime_id':job['runtime_id'], 'challenge':job['challenge'],
            'container_id':'c' * 64, 'token':'t' * 43,
            'workspace_key':base64.urlsafe_b64encode(b'k' * 32).decode().rstrip('='),
            'evidence':{'profile':'jupyter-cpu-v1', 'container_id':'c' * 64,
                'runtime_id':job['runtime_id'], 'image_id':self.policy.image_id,
                'source_sha256':self.policy.source_sha256, 'namespace':self.policy.namespace,
                'upstream':'172.30.0.3', 'network_id':'e' * 64,
                'security':self.security(), 'observed_at':time.time()}}

    def test_legacy_claim_cannot_consume_a_jupyter_job(self):
        # The dedicated deployment removes this route entirely; the legacy
        # URLConf must independently retain its framework-filtering safety gate.
        with self.settings(ROOT_URLCONF='config.urls'):
            response = self.client.post(f'/agent/hosts/{self.host.pk}/claim/', data='{}',
                content_type='application/json', secure=True, HTTP_AUTHORIZATION='Bearer host-test-token')
        self.assertEqual(response.status_code, 204)
        job = self.claim()
        self.assertEqual(job['framework'], 'jupyter_cpu')
        self.assertEqual(len(job['challenge']), 64)

    def test_ready_requires_independent_python_and_saves_only_encrypted_secrets(self):
        job = self.claim()
        response = self.post('report', self.start_report(job))
        self.assertEqual(response.status_code, 200)
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'ready')
        self.assertEqual(self.rental.runtime_mode, 'jupyter-cpu-v1')
        self.assertEqual(self.rental.expires_at, self.rental.started_at + timedelta(minutes=60))
        runtime = self.models.NotebookRuntime.objects.get(rental=self.rental)
        self.assertNotIn(b't' * 43, bytes(runtime.token_ciphertext))
        self.assertNotIn('t' * 43, response.content.decode())
        self.assertIsNotNone(runtime.verified_at)
        self.probe.assert_awaited_once()

    def test_missing_kernel_execution_can_never_be_ready(self):
        job = self.claim()
        self.probe.return_value = {'python_executed':False}
        self.assertEqual(self.post('report', self.start_report(job)).status_code, 400)
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'starting')

    def test_stale_evidence_and_unconfined_kernel_are_rejected(self):
        job = self.claim()
        report = self.start_report(job)
        report['evidence']['observed_at'] -= 90
        self.assertEqual(self.post('report', report).status_code, 400)
        report = self.start_report(job)
        report['evidence']['security']['Seccomp'] = 0
        self.assertEqual(self.post('report', report).status_code, 400)
        self.probe.assert_not_awaited()

    def test_loopback_or_unknown_upstream_is_not_accepted(self):
        job = self.claim()
        for address in ('127.0.0.1', '169.254.169.254', 'localhost', 'https://evil', '8.8.8.8'):
            report = self.start_report(job)
            report['evidence']['upstream'] = address
            self.assertEqual(self.post('report', report).status_code, 400)
        self.probe.assert_not_awaited()

    def test_repeated_success_does_not_execute_again_or_extend_rental(self):
        job = self.claim()
        report = self.start_report(job)
        self.assertEqual(self.post('report', report).status_code, 200)
        self.rental.refresh_from_db()
        started, expires = self.rental.started_at, self.rental.expires_at
        self.assertEqual(self.post('report', report).status_code, 200)
        self.rental.refresh_from_db()
        self.assertEqual((self.rental.started_at, self.rental.expires_at), (started, expires))
        self.probe.assert_awaited_once()

    def test_disabled_policy_and_stale_watchdog_do_not_start_jobs(self):
        self.policy.enabled = False
        self.policy.save()
        self.assertEqual(self.post('claim').status_code, 204)
        self.policy.enabled = True
        self.policy.watchdog_seen_at = timezone.now() - timedelta(minutes=5)
        self.policy.save()
        self.assertEqual(self.post('claim').status_code, 204)

    def test_stop_still_claimable_when_sharing_and_policy_are_disabled(self):
        job = self.claim()
        self.assertEqual(self.post('report', self.start_report(job)).status_code, 200)
        self.rental.refresh_from_db()
        self.rental.status, self.rental.agent_claim_id = 'stopping', None
        self.rental.save()
        self.policy.enabled = False
        self.policy.save()
        self.host.sharing_enabled = False
        self.host.save()
        stop = self.claim()
        self.assertEqual(stop['operation'], 'stop')
        failure = {k: stop[k] for k in ('rental_id', 'claim_id', 'operation')}
        self.assertEqual(self.post('report', failure | {'success':False, 'error':'STOP_FAILED'}).status_code, 200)
        self.rental.refresh_from_db()
        self.assertEqual(self.rental.status, 'stopping')
        self.assertIsNone(self.rental.ended_at)

    def test_general_docker_gate_stays_closed(self):
        job = self.claim()
        with self.settings(ROOT_URLCONF='config.urls'):
            response = self.client.post(f'/agent/hosts/{self.host.pk}/report/',
                data=json.dumps(self.start_report(job)), content_type='application/json', secure=True,
                HTTP_AUTHORIZATION='Bearer host-test-token')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(settings.GPU_ENABLE_DOCKER_REPORTS)
