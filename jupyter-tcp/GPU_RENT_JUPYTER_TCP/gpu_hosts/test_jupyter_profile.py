"""Deployment guards must fail before Docker or a database is touched."""
import importlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import os
import subprocess
import sys


class JupyterIsolationTests(unittest.TestCase):
    def support(self):
        self.assertIsNotNone(importlib.util.find_spec('tools.jupyter_support'),
                             'Jupyter needs its own explicit database isolation guard')
        return importlib.import_module('tools.jupyter_support')

    def test_missing_marker_never_falls_back_to_original_database(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                support.load_jupyter_run(directory)
            self.assertFalse((Path(directory) / 'db.sqlite3').exists())

    def test_new_runs_have_distinct_namespaces_and_fixed_database_names(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as directory:
            first = support.create_jupyter_run(Path(directory))
            second = support.create_jupyter_run(Path(directory))
            a, b = support.load_jupyter_run(first), support.load_jupyter_run(second)
            self.assertNotEqual(a['namespace'], b['namespace'])
            self.assertEqual(a['database'], first / 'jupyter-e2e.sqlite3')
            self.assertFalse(a['database'].exists())

    def test_relative_and_tampered_markers_are_rejected(self):
        support = self.support()
        with self.assertRaises(ValueError):
            support.load_jupyter_run('relative/run')
        with tempfile.TemporaryDirectory() as directory:
            run = support.create_jupyter_run(Path(directory))
            path = run / support.MARKER
            marker = json.loads(path.read_text())
            marker['namespace'] = 'existing-installation'
            path.write_text(json.dumps(marker))
            with self.assertRaises(ValueError):
                support.load_jupyter_run(run)

    def test_symlink_run_cannot_alias_another_database(self):
        support = self.support()
        with tempfile.TemporaryDirectory() as directory:
            run = support.create_jupyter_run(Path(directory))
            alias = Path(directory) / 'alias'
            try:
                alias.symlink_to(run, target_is_directory=True)
            except OSError:
                self.skipTest('Creating symlinks requires Windows developer mode/privilege')
            with self.assertRaises(ValueError):
                support.load_jupyter_run(alias)

    def test_django_key_can_come_from_a_file_without_plaintext_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'key'
            key.write_bytes(b'k' * 32)
            env = os.environ | {'DJANGO_SECRET_KEY': '', 'DJANGO_DEBUG': '0',
                                'DJANGO_SECRET_KEY_FILE': str(key)}
            result = subprocess.run([sys.executable, '-c',
                "from config.settings import SECRET_KEY; assert SECRET_KEY == '6b' * 32"],
                env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, 'Django Web needs file-based secrets')


class JupyterProfileTests(unittest.TestCase):
    def profile(self):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.jupyter_profile'),
                             'Jupyter must have a separate fail-closed profile')
        return importlib.import_module('gpu_hosts.jupyter_profile')

    def test_old_or_unknown_engine_is_not_approved_for_deployment(self):
        profile = self.profile()
        for version in ('27.2.0', '27.99.9', '', 'invalid', '28.0.0-rc1'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                profile.validate_engine({'ServerVersion': version, 'OSType': 'linux'})
        profile.validate_engine({'ServerVersion': '28.0.0', 'OSType': 'linux'})
        with self.assertRaises(ValueError):
            profile.validate_engine({'ServerVersion': '29.0.0', 'OSType': 'windows'})

    def test_missing_approved_manifest_and_mutable_image_are_rejected(self):
        profile = self.profile()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'profile.json'
            with self.assertRaises(ValueError):
                profile.load_profile(path)
            path.write_text(json.dumps({'profile': 'jupyter-cpu-v1', 'image_id': 'python:latest'}))
            with self.assertRaises(ValueError):
                profile.load_profile(path)

    def test_runtime_identity_rejects_path_traversal_and_bool_rental(self):
        profile = self.profile()
        for rental, runtime in ((True, 'a' * 32), (0, 'a' * 32), (1, '../a'), (1, 'not-a-uuid')):
            with self.subTest(rental=rental, runtime=runtime), self.assertRaises(ValueError):
                profile.runtime_identity('nb-unit', rental, runtime)
        name, labels = profile.runtime_identity('nb-unit', 7, 'a' * 32)
        self.assertEqual(name, 'gpu-rent-nb-unit-7')
        self.assertEqual(labels['gpu-rent.runtime-id'], 'a' * 32)
        self.assertEqual(labels['gpu-rent.profile'], 'jupyter-cpu-v1')

    def test_plaintext_credentials_are_not_printed_by_runtime_state(self):
        profile = self.profile()
        value = profile.RuntimeState(container_id='c' * 64, runtime_id='a' * 32,
                                     upstream='172.30.0.3', token='secret-marker')
        self.assertNotIn('secret-marker', repr(value))
