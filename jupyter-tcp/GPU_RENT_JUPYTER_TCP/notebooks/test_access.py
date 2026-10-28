import importlib
import importlib.util
from datetime import timedelta
from unittest import skipUnless
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rentals.models import Rental


@skipUnless(apps.is_installed('notebooks'),'Opt-in Jupyter settings required')
class AccessTests(TestCase):
    def test_owner_status_has_no_internal_endpoint_or_notebook_secret(self):
        response=self.client.get(f'/notebooks/rentals/{self.runtime.rental_id}/status/',secure=True)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['status'],'ready')
        self.assertNotIn(b'172.30.0.3',response.content)
        self.assertNotIn(b'private-jupyter-token',response.content)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f'/notebooks/rentals/{self.runtime.rental_id}/status/',secure=True).status_code,404)
    def setUp(self):
        from .models import NotebookRuntime
        from .models import HostRuntimePolicy
        from gpu_hosts.models import GPUHost,GPUDevice
        from .services import _aad
        from gpu_hosts.workspace_store import seal
        self.user = get_user_model().objects.create_user('owner',password='safe-test-password')
        self.other = get_user_model().objects.create_user('other',password='safe-test-password')
        self.client.force_login(self.user)
        self.session = self.client.session.session_key
        self.host_model=GPUHost.objects.create(owner=self.user,name='test-cpu',sharing_enabled=True,
            connection_status='online',last_heartbeat_at=timezone.now())
        device=GPUDevice.objects.create(host=self.host_model,gpu_index=0,name='CPU placeholder',vram_gb=16,is_enabled=True)
        self.policy=HostRuntimePolicy.objects.create(host=self.host_model,enabled=True,
            namespace=settings.GPU_DOCKER_NAMESPACE,watchdog_seen_at=timezone.now(),
            image_id='sha256:'+'a'*64,source_sha256='b'*64)
        rental = Rental.objects.create(user=self.user,assigned_gpu=device,framework='jupyter_cpu',status='ready',
            runtime_mode='jupyter-cpu-v1',expires_at=timezone.now()+timedelta(minutes=10))
        self.runtime = NotebookRuntime.objects.create(rental=rental,
            namespace=settings.GPU_DOCKER_NAMESPACE,container_id='c'*64,
            upstream='172.30.0.3',verified_at=timezone.now(),bootstrap_expires_at=timezone.now())
        self.runtime.token_ciphertext = seal(settings.JUPYTER_MASTER_KEY,b'private-jupyter-token',_aad(self.runtime,'token'))
        self.runtime.evidence={'image_id':self.policy.image_id,'source_sha256':self.policy.source_sha256}
        self.runtime.save()
        self.host = self.runtime.pk.hex+'.nb.localhost:'+str(settings.JUPYTER_PUBLIC_PORT)
        self.assertIsNotNone(importlib.util.find_spec('notebooks.access'),'Owner/session gateway authorization required')
        self.access = importlib.import_module('notebooks.access')

    def test_stale_agent_watchdog_or_disabled_policy_revokes_existing_entry(self):
        cookie,_=self.enter()
        self.host_model.last_heartbeat_at=timezone.now()-timedelta(seconds=31); self.host_model.save()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)
        self.host_model.last_heartbeat_at=timezone.now(); self.host_model.save()
        self.policy.watchdog_seen_at=timezone.now()-timedelta(seconds=31); self.policy.save()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)
        self.policy.watchdog_seen_at=timezone.now(); self.policy.enabled=False; self.policy.save()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)

    def enter(self):
        grant = self.access.issue_launch_grant(self.user,self.session,self.runtime.pk)
        return self.access.redeem_grant(grant,self.host)

    def test_owner_enters_without_jupyter_token_and_grant_is_one_use(self):
        grant = self.access.issue_launch_grant(self.user,self.session,self.runtime.pk)
        cookie, csrf = self.access.redeem_grant(grant,self.host)
        route = self.access.authorize_runtime(cookie,self.host)
        self.assertEqual(route.upstream,'172.30.0.3')
        self.assertNotIn('private-jupyter-token',repr(route))
        self.assertGreaterEqual(len(cookie),43)
        self.assertGreaterEqual(len(csrf),43)
        with self.assertRaises(ValueError): self.access.redeem_grant(grant,self.host)

    def test_other_owner_wrong_host_or_logged_out_session_is_denied(self):
        with self.assertRaises(ValueError):
            self.access.issue_launch_grant(self.other,self.session,self.runtime.pk)
        cookie, _ = self.enter()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,'b'*32+'.nb.localhost:8443')
        self.client.logout()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)

    def test_expiry_stopping_generation_change_and_password_change_revoke_entry(self):
        cookie, _ = self.enter()
        rental = self.runtime.rental
        rental.status = 'stopping'; rental.save()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)
        rental.status = 'ready'; rental.save()
        self.runtime.generation += 1; self.runtime.save()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)
        cookie, _ = self.enter()
        self.user.set_password('changed-test-password'); self.user.save()
        with self.assertRaises(ValueError): self.access.authorize_runtime(cookie,self.host)

    def test_grant_expires_in_30_seconds_and_does_not_survive_rental_expiry(self):
        from .models import LaunchGrant
        grant = self.access.issue_launch_grant(self.user,self.session,self.runtime.pk)
        LaunchGrant.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(ValueError): self.access.redeem_grant(grant,self.host)
        rental = self.runtime.rental
        rental.expires_at = timezone.now()-timedelta(seconds=1); rental.save()
        with self.assertRaises(ValueError): self.access.issue_launch_grant(self.user,self.session,self.runtime.pk)
