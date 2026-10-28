"""Fail-closed isolation for a disposable, retained real-HTTP test database."""

import hashlib
import json
from pathlib import Path
import uuid

from django.core.exceptions import ImproperlyConfigured

MARKER = '.gpu-rent-http-test.json'


def create_run_directory(parent):
    run_id = uuid.uuid4().hex
    directory = Path(parent).resolve() / f'http-e2e-{run_id}'
    directory.mkdir(parents=True, exist_ok=False)
    (directory / MARKER).write_text(json.dumps({
        'format': 'gpu-rent-http-e2e-v1', 'run_id': run_id, 'namespace': f'http-{run_id}',
    }), encoding='utf-8')
    return directory


def read_run_marker(directory):
    try:
        marker = json.loads((Path(directory) / MARKER).read_text(encoding='utf-8'))
        run_id = marker['run_id']
        if (marker.get('format') != 'gpu-rent-http-e2e-v1'
                or uuid.UUID(hex=run_id).hex != run_id
                or marker.get('namespace') != f'http-{run_id}'):
            raise ValueError('Invalid test marker')
        return marker
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ImproperlyConfigured('A valid HTTP E2E run marker is required') from exc


def isolated_database(project_root, environ):
    value = environ.get('GPU_HTTP_E2E_RUN_DIR', '')
    if not value or not Path(value).is_absolute():
        raise ImproperlyConfigured('Set GPU_HTTP_E2E_RUN_DIR to an absolute marked test directory')
    directory = Path(value).resolve()
    read_run_marker(directory)
    database = (directory / 'http-e2e.sqlite3').resolve()
    if database.parent != directory or database == (Path(project_root) / 'db.sqlite3').resolve():
        raise ImproperlyConfigured('Refusing a database outside the isolated HTTP test directory')
    return database


def file_hash(path):
    path = Path(path)
    if not path.exists():
        return None
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def require_terminated(container):
    """Independent inspect assertion used before runner cleanup or reassignment."""
    container.reload()
    state = container.attrs.get('State', {})
    if state.get('Running') is not False or state.get('Status') not in ('created', 'exited', 'dead'):
        raise AssertionError('Independent Docker inspect has not confirmed container termination')
    return dict(state)
