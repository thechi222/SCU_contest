"""Real filesystem/crypto tests: hostile kernel bytes never become host paths."""
import importlib
import importlib.util
import io
from pathlib import Path
import secrets
import tarfile
import tempfile
import unittest
import zipfile


def archive(name='workspace/lesson.ipynb', data=b'notebook-marker', kind=tarfile.REGTYPE):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as tar:
        member = tarfile.TarInfo(name)
        member.type = kind
        member.linkname = '/etc/passwd' if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE) else ''
        member.size = len(data) if kind == tarfile.REGTYPE else 0
        tar.addfile(member, io.BytesIO(data) if member.isfile() else None)
    return output.getvalue()


class WorkspaceTests(unittest.TestCase):
    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.workspace_store'),
                             'Encrypted bounded workspace storage must exist')
        return importlib.import_module('gpu_hosts.workspace_store')

    def test_checkpoint_is_encrypted_and_survives_new_store_instance(self):
        module = self.module()
        key = secrets.token_bytes(32)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'private'
            store = module.WorkspaceStore(root, key, 'nb-tests')
            checkpoint = store.checkpoint('a' * 32, [archive()])
            sealed = checkpoint.path.read_bytes()
            self.assertNotIn(b'notebook-marker', sealed)
            again = module.WorkspaceStore(root, key, 'nb-tests')
            plain = again.read('a' * 32, checkpoint.sequence)
            self.assertEqual(module.validated_files(plain), [('lesson.ipynb', b'notebook-marker')])
            zipped = module.export_zip(plain)
            with zipfile.ZipFile(io.BytesIO(zipped)) as z:
                self.assertEqual(z.read('lesson.ipynb'), b'notebook-marker')

    def test_tampering_or_cross_runtime_copy_is_not_a_valid_snapshot(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32), 'nb-tests')
            first = store.checkpoint('a' * 32, [archive()])
            second = store.checkpoint('b' * 32, [archive()])
            second.path.write_bytes(first.path.read_bytes())
            with self.assertRaises(ValueError):
                store.read('b' * 32, second.sequence)
            value = bytearray(first.path.read_bytes())
            value[-1] ^= 1
            first.path.write_bytes(value)
            with self.assertRaises(ValueError):
                store.read('a' * 32, first.sequence)

    def test_archive_paths_links_devices_and_duplicates_are_rejected(self):
        module = self.module()
        for name in ('../escape', '/etc/passwd', 'workspace/../../escape',
                     'workspace/C:/secret', 'workspace/a\\b', 'workspace//bad', 'other/file'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                module.validated_files(archive(name))
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                module.validated_files(archive(kind=kind))
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w') as tar:
            for name in ('workspace/A.txt', 'workspace/a.txt'):
                member = tarfile.TarInfo(name)
                member.size = 1
                tar.addfile(member, io.BytesIO(b'x'))
        with self.assertRaises(ValueError):
            module.validated_files(output.getvalue())

    def test_chunk_limit_prevents_unbounded_input_before_publication(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32),
                                          'nb-tests', archive_limit=16384)
            with self.assertRaises(ValueError):
                store.checkpoint('a' * 32, [b'x' * 17000])
            self.assertEqual(list(store.root.rglob('*.gcm')), [])

    def test_periodic_budget_preserves_final_slot_and_never_removes_history(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32),
                                          'nb-tests', archive_limit=16384,
                                          rental_limit=40000, total_limit=100000,
                                          final_reserve=16384)
            first = store.checkpoint('a' * 32, [archive(data=b'first')])
            with self.assertRaises(module.StorageQuotaExceeded):
                store.checkpoint('a' * 32, [archive(data=b'second')])
            last = store.checkpoint('a' * 32, [archive(data=b'last')], final=True)
            self.assertTrue(first.path.exists())
            self.assertEqual(last.sequence, 2)
            self.assertEqual(module.validated_files(store.read('a' * 32, 1)), [('lesson.ipynb', b'first')])

    def test_unchanged_content_reuses_successful_checkpoint(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32), 'nb-tests')
            first = store.checkpoint('a' * 32, [archive()])
            second = store.checkpoint('a' * 32, [archive()])
            self.assertEqual(first.sequence, second.sequence)
            self.assertEqual(len(list(store.root.rglob('*.gcm'))), 1)

    def test_cross_process_lock_refuses_a_second_writer(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'private'
            store = module.WorkspaceStore(root, secrets.token_bytes(32), 'nb-tests')
            with module.exclusive_lock(store.root / '.test-lock'):
                with self.assertRaises(module.StoreBusy):
                    with module.exclusive_lock(store.root / '.test-lock'):
                        self.fail('The second writer must not enter')

    def test_invalid_runtime_does_not_create_paths_outside_store(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32), 'nb-tests')
            for runtime in ('../escape', 'A' * 32, '', False):
                with self.subTest(runtime=runtime), self.assertRaises(ValueError):
                    store.checkpoint(runtime, [archive()])

    def test_journal_is_authenticated_encrypted_and_locked(self):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.jupyter_journal'),
                             'Recoverable Agent credentials require a protected journal')
        module = importlib.import_module('gpu_hosts.jupyter_journal')
        with tempfile.TemporaryDirectory() as directory:
            root, key = Path(directory) / 'private', secrets.token_bytes(32)
            journal = module.Journal(root, key, 'nb-tests')
            with journal.lock():
                journal.write('a' * 32, {'token': 'secret-marker', 'container_id': 'c' * 64})
            for path in root.rglob('*'):
                if path.is_file():
                    self.assertNotIn(b'secret-marker', path.read_bytes())
            with module.Journal(root, key, 'nb-tests').lock() as recovered:
                self.assertEqual(recovered.read('a' * 32)['container_id'], 'c' * 64)

    def test_empty_directories_are_saved_and_exported(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32), 'nb-tests')
            first = store.checkpoint('a' * 32, [archive()])
            second = store.checkpoint('a' * 32, [archive('workspace/empty', kind=tarfile.DIRTYPE)])
            third = store.checkpoint('a' * 32, [archive('workspace/different', kind=tarfile.DIRTYPE)])
            self.assertGreater(third.sequence, second.sequence)
            self.assertGreater(second.sequence, first.sequence)
            with zipfile.ZipFile(io.BytesIO(module.export_zip(store.read('a' * 32, second.sequence)))) as z:
                self.assertEqual(z.namelist(), ['empty/'])

    def test_implicit_parent_directories_count_towards_inode_limit(self):
        module = self.module()
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w') as tar:
            for i in range(4096):
                member = tarfile.TarInfo(f'workspace/dir-{i}/leaf.txt')
                member.size = 0
                tar.addfile(member, io.BytesIO())
        with self.assertRaises(ValueError):
            module.validated_files(output.getvalue())

    def test_global_quota_reserves_a_final_slot_for_every_active_rental(self):
        module = self.module()
        with tempfile.TemporaryDirectory() as directory:
            store = module.WorkspaceStore(Path(directory) / 'private', secrets.token_bytes(32),
                                          'nb-tests', archive_limit=16384, rental_limit=50000,
                                          total_limit=50000, final_reserve=16384)
            self.assertTrue(hasattr(store, 'reserve_runtime'), 'Reserve final bytes before Docker start')
            store.reserve_runtime('a' * 32)
            store.reserve_runtime('b' * 32)
            with self.assertRaises(module.StorageQuotaExceeded):
                store.checkpoint('c' * 32, [archive()])
            self.assertIsNotNone(store.checkpoint('a' * 32, [archive()], final=True))
            self.assertIsNotNone(store.checkpoint('b' * 32, [archive()], final=True))
