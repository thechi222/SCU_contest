"""Isolation guards for the real-HTTP runner; no Docker daemon required."""

import importlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class HTTPIsolationTests(SimpleTestCase):
    def support(self):
        self.assertIsNotNone(importlib.util.find_spec('tools.http_e2e_support'),
                             'The HTTP verification isolation guards must exist')
        return importlib.import_module('tools.http_e2e_support')

    def test_missing_run_directory_never_falls_back_to_original_database(self):
        support = self.support()
        with self.assertRaises(ImproperlyConfigured):
            support.isolated_database(Path.cwd(), {})

    def test_new_runs_never_reuse_an_existing_database_or_namespace(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as parent:
            first = support.create_run_directory(Path(parent))
            second = support.create_run_directory(Path(parent))
            self.assertNotEqual(first, second)
            self.assertFalse((first / 'http-e2e.sqlite3').exists())
            self.assertNotEqual(support.read_run_marker(first)['namespace'],
                                support.read_run_marker(second)['namespace'])

    def test_existing_directory_without_marker_is_rejected(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as parent:
            with self.assertRaises(ImproperlyConfigured):
                support.isolated_database(Path.cwd(), {'GPU_HTTP_E2E_RUN_DIR': parent})

    def test_relative_directory_is_rejected(self):
        support = self.support()
        with self.assertRaises(ImproperlyConfigured):
            support.isolated_database(Path.cwd(), {'GPU_HTTP_E2E_RUN_DIR': 'work/test'})

    def test_database_path_stays_in_marked_run_and_does_not_create_original(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent)
            run = support.create_run_directory(root / 'runs')
            database = support.isolated_database(root, {'GPU_HTTP_E2E_RUN_DIR': str(run)})
            self.assertEqual(database, run / 'http-e2e.sqlite3')
            self.assertFalse((root / 'db.sqlite3').exists())

    def test_tampered_namespace_marker_is_rejected(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as parent:
            run = support.create_run_directory(Path(parent))
            marker = support.read_run_marker(run)
            marker['namespace'] = 'an-existing-user-namespace'
            (run / '.gpu-rent-http-test.json').write_text(json.dumps(marker), encoding='utf-8')
            with self.assertRaises(ImproperlyConfigured):
                support.isolated_database(Path.cwd(), {'GPU_HTTP_E2E_RUN_DIR': str(run)})

    def test_hash_of_absent_database_does_not_create_it(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / 'db.sqlite3'
            self.assertIsNone(support.file_hash(path))
            self.assertFalse(path.exists())

    def termination_check(self):
        support = self.support()
        check = getattr(support, 'require_terminated', None)
        self.assertIsNotNone(check, 'Independent termination observation must exist')
        return check

    def test_independent_observer_rejects_unhealthy_but_running_container(self):
        check = self.termination_check()
        target = SimpleNamespace(attrs={'State': {'Running': True, 'Status': 'running',
                                                  'Health': {'Status': 'unhealthy'}}}, reload=lambda: None)
        with self.assertRaises(AssertionError):
            check(target)

    def test_independent_observer_accepts_only_confirmed_terminal_states(self):
        check = self.termination_check()
        for state in ('created', 'exited', 'dead'):
            target = SimpleNamespace(attrs={'State': {'Running': False, 'Status': state}}, reload=lambda: None)
            self.assertEqual(check(target)['Status'], state)

    def test_independent_observer_rejects_missing_or_contradictory_state(self):
        check = self.termination_check()
        for state in ({}, {'Status': 'exited'}, {'Running': False, 'Status': 'running'}):
            target = SimpleNamespace(attrs={'State': state}, reload=lambda: None)
            with self.assertRaises(AssertionError):
                check(target)

    def test_independent_observer_reloads_stale_inspect_before_deciding(self):
        check = self.termination_check()
        target = SimpleNamespace(attrs={'State': {'Running': True, 'Status': 'running'}})
        target.reload = lambda: setattr(target, 'attrs', {'State': {'Running': False, 'Status': 'exited'}})
        self.assertEqual(check(target)['Status'], 'exited')
