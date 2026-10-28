"""Stateful host protocol tests; real encrypted journals and workspace stores."""
import base64
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import secrets
import tarfile
import tempfile
import time
import unittest
from unittest.mock import Mock

from .jupyter_journal import Journal
from .jupyter_profile import RuntimeState
from .workspace_store import WorkspaceStore, write_private


def timestamp(seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def workspace_archive():
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as archive:
        member = tarfile.TarInfo('workspace/lesson.ipynb')
        member.size = 15
        archive.addfile(member, io.BytesIO(b'private-content'))
    return output.getvalue()


class AgentTests(unittest.TestCase):
    def test_watchdog_liveness_check_never_creates_missing_private_directories(self):
        from .jupyter_agent import watchdog_fresh
        with tempfile.TemporaryDirectory() as directory:
            parent=Path(directory)/'host-agent'
            self.assertFalse(watchdog_fresh(parent/'journal/watchdog.json','nb-missing'))
            self.assertFalse(parent.exists())

    def test_final_upload_is_retried_after_stop_and_central_recovery(self):
        agent=self.agent(); agent.poll()
        self.transport.upload.side_effect=OSError('HTTPS unavailable')
        self.assertTrue(agent.stop(self.runtime))
        self.assertEqual(self.record().get('pending_final_sequence'),1)
        self.transport.upload.side_effect=lambda *args: self.uploads.append(args) or (200,{})
        agent.reconcile()
        self.assertIsNone(self.record().get('pending_final_sequence'))
        self.assertTrue(self.uploads[-1][4])

    def test_lost_ready_reply_then_bootstrap_expiry_recovers_a_stop_claim(self):
        original=self.central
        def lost(operation,payload):
            value=original(operation,payload)
            if operation=='report' and payload.get('operation')=='start' and payload.get('success'):
                raise OSError('response lost')
            return value
        self.transport.post.side_effect=lost
        agent=self.agent(); agent.poll()
        self.update(deadline_monotonic=time.monotonic()-1)
        self.transport.post.side_effect=OSError('offline')
        agent.reconcile()
        self.transport.post.side_effect=self.central
        agent.reconcile()
        self.assertEqual(self.reports[-1]['operation'],'stop')
        self.assertIs(self.record()['stop_job'],True)
    def test_unchanged_final_checkpoint_still_finalizes_central_reservation(self):
        agent=self.agent(); agent.poll(); agent.checkpoint(self.runtime)
        self.container.get_archive.return_value=(iter([workspace_archive()]),{})
        saved=agent.checkpoint(self.runtime,final=True)
        self.assertEqual(saved.sequence,1)
        self.assertEqual([value[1] for value in self.uploads],[1,1])
        self.assertEqual([value[4] for value in self.uploads],[False,True])
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime, self.cid = 'a' * 32, 'c' * 64
        self.namespace = 'nb-agent-tests'
        self.journal = Journal(self.root / 'journal', secrets.token_bytes(32), self.namespace)
        self.stamp = self.journal.root / 'watchdog.json'
        self.fresh_stamp()
        self.job = {'rental_id':7, 'claim_id':'d1875acf-02fc-4fbb-9c37-7df000b31b30',
            'runtime_id':self.runtime, 'operation':'start', 'framework':'jupyter_cpu',
            'profile':'jupyter-cpu-v1', 'namespace':self.namespace, 'challenge':'challenge',
            'duration_minutes':10, 'bootstrap_expires_at':timestamp(120)}
        self.container = Mock(id=self.cid, attrs={'State':{'Running':True, 'Status':'running'}})
        self.container.get_archive.return_value = (iter([workspace_archive()]), {})
        self.executor = Mock(namespace=self.namespace)
        self.executor._lookup.return_value = self.container
        self.evidence = {'observed_at':time.time(), 'runtime_id':self.runtime}
        self.executor.start_runtime.return_value = RuntimeState(
            self.cid, self.runtime, '172.20.0.2', '', True, self.evidence)
        self.executor.security_evidence.return_value = self.evidence
        self.status, self.expiry = 'starting', None
        self.reports, self.uploads = [], []
        self.transport = Mock()
        self.transport.post.side_effect = self.central
        self.transport.upload.side_effect = lambda *args: self.uploads.append(args) or (200, {})

    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.jupyter_agent'),
                             'CPU notebook agent must exist')
        return importlib.import_module('gpu_hosts.jupyter_agent')

    def fresh_stamp(self, **overrides):
        value = {'format':'gpu-rent-watchdog-v1', 'namespace':self.namespace,
                 'pid':os.getpid() + 100000, 'observed_monotonic':time.monotonic()}
        value.update(overrides)
        write_private(self.stamp, json.dumps(value).encode(), replace=True)

    def central(self, operation, data):
        if operation=='stop-request':
            self.status='stopping'
            return 200,{'status':'stopping','claim_id':'d1875acf-02fc-4fbb-9c37-7df000b31b30'}
        if operation in ('heartbeat', 'reserve'):
            return 200, {'status':'ok'}
        if operation == 'claim':
            return (200, dict(self.job)) if self.job else (204, None)
        if operation == 'lease':
            return 200, {'leases':[{'runtime_id':self.runtime, 'rental_id':7,
                'claim_id':self.job['claim_id'] if self.job else 'd1875acf-02fc-4fbb-9c37-7df000b31b30',
                'namespace':self.namespace, 'status':self.status, 'container_id':self.cid,
                'bootstrap_expires_at':timestamp(110), 'expires_at':self.expiry,
                'server_now':timestamp()}]}
        if operation == 'report':
            self.reports.append(data.copy())
            if data.get('success') and data['operation'] == 'start':
                self.status, self.expiry = 'ready', timestamp(600)
            return 200, {'status':self.status, 'expires_at':self.expiry, 'server_now':timestamp()}
        raise AssertionError(operation)

    def agent(self):
        return self.module().JupyterAgent(self.transport, self.executor, self.journal,
            self.root / 'checkpoints', self.stamp)

    def record(self):
        with self.journal.lock():
            return self.journal.read(self.runtime)

    def update(self, **changes):
        with self.journal.lock():
            value = self.journal.read(self.runtime)
            value.update(changes)
            self.journal.write(self.runtime, value)

    def test_secrets_and_bootstrap_deadline_are_durable_before_create(self):
        def create(**values):
            record = self.record()
            self.assertEqual(values['token'], record['token'])
            self.assertEqual(len(base64.urlsafe_b64decode(record['workspace_key'] + '=')), 32)
            self.assertGreater(record['deadline_monotonic'], time.monotonic())
            self.assertLessEqual(record['deadline_monotonic'], time.monotonic() + 120)
            self.assertIn('reserve', [call.args[0] for call in self.transport.post.call_args_list])
            return RuntimeState(self.cid, self.runtime, '172.20.0.2', '', True, self.evidence)
        self.executor.start_runtime.side_effect = create
        self.assertEqual(self.agent().poll(), 'start')
        record = self.record()
        self.assertEqual(record['phase'], 'ready')
        self.assertGreater(record['deadline_monotonic'], time.monotonic() + 590)
        self.assertNotIn(record['token'].encode(), (self.journal.root / (self.runtime + '.state')).read_bytes())

    def test_missing_stale_or_same_process_watchdog_refuses_start(self):
        for values in ({'observed_monotonic':time.monotonic()-31}, {'pid':os.getpid()},
                       {'observed_monotonic':time.monotonic()+30}, {'extra':'unknown'}):
            with self.subTest(values=values):
                self.fresh_stamp(**values)
                self.assertEqual(self.agent().poll(), 'watchdog_unavailable')
        self.executor.start_runtime.assert_not_called()

    def test_ambiguous_report_is_reconciled_after_process_restart_without_create(self):
        original = self.central
        def lost(operation, payload):
            result = original(operation, payload)
            if operation == 'report' and payload.get('success'):
                raise OSError('response lost')
            return result
        self.transport.post.side_effect = lost
        self.agent().poll()
        self.assertEqual(self.record()['phase'], 'report_pending')
        self.transport.post.side_effect = self.central
        again = self.agent()
        again.reconcile()
        self.assertEqual(self.record()['phase'], 'ready')
        self.executor.start_runtime.assert_called_once()
        self.executor.stop_runtime.assert_not_called()

    def test_report_4xx_stops_and_reports_exact_rejection_code(self):
        def rejected(operation, payload):
            if operation == 'report' and payload.get('operation')=='start' and payload.get('success'):
                return 400, {'error':'no'}
            return self.central(operation, payload)
        self.transport.post.side_effect = rejected
        self.agent().poll()
        self.executor.stop_runtime.assert_called_once_with(7, self.runtime, self.cid)
        self.assertEqual(self.reports[-1]['error'], 'REPORT_REJECTED')
        self.assertIs(self.reports[-1]['stopped'], True)

    def test_failed_stop_keeps_identity_and_false_confirmation(self):
        self.agent().poll()
        self.executor.stop_runtime.side_effect = RuntimeError('unavailable')
        self.assertFalse(self.agent().stop(self.runtime, error='LEASE_EXPIRED'))
        self.assertEqual(self.record()['phase'], 'stopping')
        self.assertEqual(self.record()['container_id'], self.cid)
        self.assertIs(self.reports[-1]['stopped'], False)
        self.assertEqual(self.reports[-1]['operation'],'stop')

    def test_watchdog_stop_intent_cannot_be_overwritten_by_a_late_ready_ack(self):
        agent=self.agent(); agent.poll()
        self.update(stopped=True,phase='stopped_pending')
        with self.assertRaises(ValueError):
            agent._ready_deadline(self.runtime,{'expires_at':timestamp(3600),'server_now':timestamp()})
        self.assertEqual(self.record()['phase'],'stopped_pending')

    def test_checkpoint_is_encrypted_uploaded_and_unpaused(self):
        agent = self.agent()
        agent.poll()
        checkpoint = agent.checkpoint(self.runtime)
        self.container.pause.assert_called_once()
        self.container.unpause.assert_called_once()
        self.container.get_archive.assert_called_once_with('/workspace', chunk_size=4*1024*1024)
        uploaded = self.uploads[-1]
        self.assertEqual(uploaded[:3], (self.runtime, 1, checkpoint.sha256))
        self.assertNotIn(b'private-content', uploaded[3])
        record = self.record()
        key = base64.urlsafe_b64decode(record['workspace_key'] + '=')
        store = WorkspaceStore(self.root / 'checkpoints', key, self.namespace)
        self.assertIn(b'private-content', store.read(self.runtime, 1))
        self.assertEqual(record['uploaded_sequence'], 1)

    def test_failed_final_snapshot_still_stops_and_never_claims_saved(self):
        agent = self.agent()
        agent.poll()
        self.container.get_archive.side_effect = OSError('archive failed')
        self.assertTrue(agent.stop(self.runtime, error='LEASE_EXPIRED'))
        self.container.unpause.assert_called_once()
        self.assertEqual(self.reports[-1]['error'], 'SNAPSHOT_FAILED')
        self.assertIs(self.reports[-1]['stopped'], True)
        self.assertIsNone(self.record().get('uploaded_sequence'))

    def test_expired_local_deadline_stops_when_central_is_down(self):
        agent = self.agent()
        agent.poll()
        self.update(deadline_monotonic=time.monotonic()-1)
        self.transport.post.side_effect = OSError('offline')
        agent.reconcile()
        self.executor.stop_runtime.assert_called_once_with(7, self.runtime, self.cid)
        self.assertIs(self.record()['stopped'], True)

    def test_lease_cannot_extend_a_committed_ready_deadline(self):
        agent = self.agent()
        agent.poll()
        old = self.record()['deadline_monotonic']
        self.expiry = timestamp(3600)
        agent.reconcile()
        self.assertLessEqual(self.record()['deadline_monotonic'], old)

    def test_start_journal_recovery_only_inspects_or_stops_never_creates(self):
        agent = self.agent()
        agent.poll()
        self.update(phase='creating', container_id='')
        self.status, self.expiry = 'starting', None
        self.executor.start_runtime.reset_mock()
        agent.reconcile()
        self.executor.start_runtime.assert_not_called()
        self.assertEqual(self.record()['container_id'], self.cid)

    def test_wrong_host_or_claim_lease_stops_instead_of_adopting(self):
        agent = self.agent()
        agent.poll()
        def wrong(operation, payload):
            code, value = self.central(operation, payload)
            if operation == 'lease':
                value['leases'][0]['namespace'] = 'other-host'
            return code, value
        self.transport.post.side_effect = wrong
        agent.reconcile()
        self.executor.stop_runtime.assert_called_once()

    def test_duplicate_worker_cannot_claim_while_another_process_lock_is_held(self):
        module = self.module()
        from .workspace_store import exclusive_lock, StoreBusy
        with exclusive_lock(self.journal.root / '.worker-lock'):
            with self.assertRaises(StoreBusy):
                self.agent().poll()
        self.executor.start_runtime.assert_not_called()

    def test_https_transport_rejects_http_and_does_not_have_watchdog_authority(self):
        module = self.module()
        with self.assertRaises(ValueError):
            module.HTTPSAgentTransport('http://localhost:8443', 1, b'x'*32, 'missing-ca')
        with self.assertRaises(ValueError):
            module.HTTPSAgentTransport('https://localhost:8443', 1, b'short', 'missing-ca')


if __name__ == '__main__':
    unittest.main()
