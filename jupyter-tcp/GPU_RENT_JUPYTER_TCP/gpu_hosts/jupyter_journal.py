"""Recover Agent secrets across runs without exposing them to Web or logs."""
from contextlib import contextmanager
import json
from pathlib import Path

from .workspace_store import (exclusive_lock, protected_directory, runtime_hex,
                              seal, unseal, write_private, _not_link)


class Journal:
    def __init__(self, root, key, namespace):
        self.root = protected_directory(Path(root))
        self.key, self.namespace = key, namespace
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError('Private journal key is required')
        self._locked = False

    @contextmanager
    def lock(self):
        if self._locked:
            raise RuntimeError('Journal lock is not reentrant')
        with exclusive_lock(self.root / '.agent-lock'):
            self._locked = True
            try:
                yield self
            finally:
                self._locked = False

    def _path(self, runtime_id):
        if not self._locked:
            raise RuntimeError('Hold the Agent journal lock before accessing state')
        return self.root / (runtime_hex(runtime_id) + '.state')

    def _aad(self, runtime_id):
        return f'journal-v1:{self.namespace}:{runtime_hex(runtime_id)}'.encode()

    def read(self, runtime_id):
        path = self._path(runtime_id)
        _not_link(path)
        if not path.exists():
            return None
        if path.stat().st_size > 262144:
            raise ValueError('Journal exceeds limit')
        try:
            data = json.loads(unseal(self.key, path.read_bytes(), self._aad(runtime_id)))
        except (ValueError, UnicodeError) as exc:
            raise ValueError('Private journal validation failed') from exc
        if not isinstance(data, dict):
            raise ValueError('Invalid private journal record')
        return data

    def write(self, runtime_id, data):
        path = self._path(runtime_id)
        raw = json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
        if len(raw) > 262000:
            raise ValueError('Journal exceeds limit')
        write_private(path, seal(self.key, raw, self._aad(runtime_id)), replace=True)

    def identities(self):
        if not self._locked:
            raise RuntimeError('Hold the Agent journal lock before listing state')
        return [runtime_hex(path.stem) for path in self.root.glob('*.state')]
