"""Independent expiry enforcement using authenticated, encrypted local state."""
import importlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from unittest.mock import Mock

from .jupyter_journal import Journal


class WatchdogTests(unittest.TestCase):
    def test_blocked_network_upload_or_heartbeat_cannot_block_local_expiry_enforcement(self):
        import threading
        entered,release=threading.Event(),threading.Event()
        def blocked(*args):
            entered.set(); release.wait(3)
            return 200,{}
        self.transport.post.side_effect=blocked
        self.record['deadline_monotonic']=time.monotonic()+60
        self.record['deadline_wall']=time.time()+60
        with self.journal.lock(): self.journal.write(self.runtime,self.record)
        watchdog=self.watchdog()
        self.assertTrue(hasattr(watchdog,'network_tick'),'Deadline enforcement must be independent from network IO')
        try:
            watchdog.tick()
            self.assertTrue(entered.wait(1))
            with self.journal.lock():
                current=self.journal.read(self.runtime); current['deadline_monotonic']=time.monotonic()-1
                self.journal.write(self.runtime,current)
            watchdog.tick()
            self.assertIs(self.read()['stopped'],True)
        finally:
            release.set()
            if getattr(watchdog,'network_worker',None): watchdog.network_worker.join(3)
    def test_runtime_operation_lock_prevents_watchdog_from_stopping_during_ack(self):
        from .workspace_store import exclusive_lock
        with exclusive_lock(self.journal.root/(self.runtime+'.operation-lock')):
            self.assertEqual(self.watchdog().enforce_deadlines(),0)
        self.executor.stop_runtime.assert_not_called()

    def test_production_watchdog_retains_an_encrypted_final_snapshot(self):
        import base64
        from .test_jupyter_agent import workspace_archive
        from .workspace_store import WorkspaceStore
        module=importlib.import_module('gpu_hosts.jupyter_watchdog')
        self.record['workspace_key']=base64.urlsafe_b64encode(b'k'*32).decode().rstrip('=')
        with self.journal.lock(): self.journal.write(self.runtime,self.record)
        self.container.attrs={'State':{'Running':True}}
        self.container.get_archive.return_value=(iter([workspace_archive()]),{})
        self.transport.upload.return_value=(200,{})
        self.assertIn('checkpoint_root',__import__('inspect').signature(module.Watchdog).parameters)
        watchdog=module.Watchdog(self.executor,self.journal,self.journal.root/'watchdog.json',
            self.transport,checkpoint_root=self.root/'snapshots')
        watchdog.enforce_deadlines()
        watchdog.network_tick()
        saved=WorkspaceStore(self.root/'snapshots',b'k'*32,'nb-test').read(self.runtime,1)
        self.assertIn(b'private-content',saved)
        self.assertEqual(self.read()['uploaded_sequence'],1)
        self.assertIs(self.read()['stopped'],True)
    def test_final_checkpoint_is_attempted_before_expired_stop_and_failure_is_recorded(self):
        module=importlib.import_module('gpu_hosts.jupyter_watchdog')
        self.assertTrue(hasattr(module.Watchdog,'final_checkpoint'))
        watchdog=self.watchdog()
        watchdog.final_checkpoint=Mock(side_effect=OSError('save failed'))
        watchdog.enforce_deadlines()
        self.assertEqual(self.read()['checkpoint_error'],'SNAPSHOT_FAILED')
        self.assertIs(self.read()['stopped'],True)
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.journal = Journal(self.root / 'private', secrets.token_bytes(32), 'nb-test')
        self.runtime, self.cid = 'a'*32, 'c'*64
        self.record = {'runtime_id':self.runtime, 'rental_id':7, 'namespace':'nb-test',
            'container_id':self.cid, 'claim_id':'claim', 'phase':'ready',
            'deadline_monotonic':time.monotonic()-1, 'clock_anchor':time.monotonic()-100,
            'deadline_wall':time.time()-1, 'stopped':False}
        with self.journal.lock():
            self.journal.write(self.runtime, self.record)
        self.executor = Mock(namespace='nb-test')
        self.container = Mock(id=self.cid)
        self.executor._lookup.return_value = self.container
        self.transport = Mock()
        self.transport.post.return_value = (200, {'status':'observed'})

    def watchdog(self):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.jupyter_watchdog'),
                             'Independent watchdog must exist')
        module = importlib.import_module('gpu_hosts.jupyter_watchdog')
        return module.Watchdog(self.executor, self.journal,
            self.journal.root / 'watchdog.json', self.transport)

    def read(self):
        with self.journal.lock():
            return self.journal.read(self.runtime)

    def test_agent_crash_does_not_prevent_expired_owned_stop(self):
        watchdog = self.watchdog()
        self.assertEqual(watchdog.enforce_deadlines(), 1)
        self.executor._check_runtime.assert_called_once_with(7, self.runtime, self.container)
        self.executor.stop_runtime.assert_called_once_with(7, self.runtime, self.cid)
        self.executor.start_runtime.assert_not_called()
        value = self.read()
        self.assertIs(value['stopped'], True)
        self.assertEqual(value['phase'], 'stopped_pending')
        self.assertEqual(value['deadline_monotonic'], self.record['deadline_monotonic'])

    def test_stop_failure_is_retained_for_retry_and_never_confirms_release(self):
        self.executor.stop_runtime.side_effect = OSError('daemon unavailable')
        self.watchdog().enforce_deadlines()
        value = self.read()
        self.assertIs(value['stopped'], False)
        self.assertEqual(value['phase'], 'stopping')
        self.assertEqual(value['error'], 'STOP_FAILED')
        self.assertEqual(value['container_id'], self.cid)

    def test_unexpired_runtime_is_not_stopped_or_extended(self):
        self.record['deadline_monotonic'] = time.monotonic()+60
        self.record['deadline_wall'] = time.time()+60
        with self.journal.lock():
            self.journal.write(self.runtime, self.record)
        self.assertEqual(self.watchdog().enforce_deadlines(), 0)
        self.executor.stop_runtime.assert_not_called()
        self.assertEqual(self.read(), self.record)

    def test_ownership_failure_never_calls_stop(self):
        self.executor._check_runtime.side_effect = ValueError('wrong namespace')
        self.watchdog().enforce_deadlines()
        self.executor.stop_runtime.assert_not_called()
        self.assertIs(self.read()['stopped'], False)

    def test_fresh_protected_stamp_has_fixed_schema_and_separate_heartbeat(self):
        watchdog = self.watchdog()
        watchdog.tick()
        if getattr(watchdog,'network_worker',None): watchdog.network_worker.join(2)
        value = json.loads((self.journal.root / 'watchdog.json').read_bytes())
        self.assertEqual(set(value), {'format','namespace','pid','observed_monotonic'})
        self.assertEqual(value['pid'], os.getpid())
        self.assertEqual(value['namespace'], 'nb-test')
        self.assertGreater(value['observed_monotonic'], time.monotonic()-2)
        self.transport.post.assert_called_once_with('watchdog', {})


if __name__ == '__main__':
    unittest.main()
