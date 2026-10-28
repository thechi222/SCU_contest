"""Failure-path protection for destructive-effect test operations."""
from types import SimpleNamespace
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from tools.jupyter_validation_cleanup import confirm_fixture_stops, may_terminate_workers


class ValidationCleanupTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{'rental_id':n,'runtime_id':str(n)*32,'container_id':str(n)*64} for n in (1,2)]
        self.stopper=Mock()
        self.client=Mock()
        def container(identifier):
            return SimpleNamespace(id=identifier,reload=lambda:None,
                attrs={'State':{'Running':False,'Status':'exited','Pid':0}})
        self.client.containers.get.side_effect=container

    def test_stop_failure_retries_and_does_not_skip_the_second_fixture(self):
        def stop(rental_id,*args):
            if rental_id==1: raise OSError('daemon unavailable')
        self.stopper.stop_runtime.side_effect=stop
        result=confirm_fixture_stops(self.client,self.stopper,self.rows)
        self.assertFalse(result['all_confirmed'])
        self.assertEqual(result['unconfirmed'],[self.rows[0]])
        self.assertTrue(result['results'][1]['confirmed_stopped'])
        self.assertEqual(self.stopper.stop_runtime.call_count,3)

    def test_inspect_failure_never_counts_as_stopped_and_retries(self):
        self.client.containers.get.side_effect=OSError('inspect failed')
        result=confirm_fixture_stops(self.client,self.stopper,self.rows)
        self.assertFalse(result['all_confirmed'])
        self.assertEqual(len(result['unconfirmed']),2)
        self.assertEqual(self.stopper.stop_runtime.call_count,4)

    def test_ambiguous_create_recovers_by_exact_owned_runtime_before_stopping(self):
        row=self.rows[0]|{'container_id':''}
        self.stopper._lookup.return_value=SimpleNamespace(id=self.rows[0]['container_id'])
        result=confirm_fixture_stops(self.client,self.stopper,[row])
        self.assertTrue(result['all_confirmed'])
        self.stopper._check_runtime.assert_any_call(1,'1'*32,self.stopper._lookup.return_value)
        self.stopper.stop_runtime.assert_called_once_with(1,'1'*32,'1'*64)

    def test_running_or_unknown_pid_is_not_stop_confirmation(self):
        for state in ({'Running':True,'Status':'running','Pid':123},
                      {'Running':False,'Status':'exited'}):
            with self.subTest(state=state):
                self.client.containers.get.return_value=None
                self.client.containers.get.side_effect=lambda identifier:SimpleNamespace(
                    id=identifier,reload=lambda:None,attrs={'State':state})
                self.assertFalse(confirm_fixture_stops(self.client,self.stopper,self.rows)['all_confirmed'])

    def test_workers_survive_an_ambiguous_policy_or_rental_request(self):
        for status in ('FAIL','BLOCKED'):
            self.assertFalse(may_terminate_workers(policy_attempted=True,status=status))
        self.assertTrue(may_terminate_workers(policy_attempted=False,status='FAIL'))
        self.assertTrue(may_terminate_workers(policy_attempted=True,status='PASS'))

    def test_unavailable_engine_is_blocked_with_a_retained_summary(self):
        from tools.verify_jupyter_network import main
        with tempfile.TemporaryDirectory() as temporary:
            evidence=Path(temporary)/'evidence'
            with patch('sys.argv',['verify','--run-dir',temporary,'--evidence-dir',str(evidence)]), \
                    patch('docker.from_env',side_effect=OSError('Engine unavailable')), \
                    patch('sys.stdout',new_callable=io.StringIO):
                self.assertEqual(main(),2)
            report=json.loads((evidence/'summary.json').read_text())
            self.assertEqual(report['status'],'BLOCKED')
            self.assertEqual(report['fixtures'],[])
