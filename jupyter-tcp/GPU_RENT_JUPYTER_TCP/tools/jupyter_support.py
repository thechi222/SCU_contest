"""Explicit, retained CPU-notebook test installations; never use normal DB."""
import json
from pathlib import Path
import uuid

MARKER = '.gpu-rent-jupyter-test.json'


def create_jupyter_run(parent):
    parent = Path(parent)
    if not parent.is_absolute():
        raise ValueError('Use an absolute test parent')
    run_id = uuid.uuid4().hex
    directory = parent / ('jupyter-' + run_id)
    directory.mkdir(parents=True, exist_ok=False)
    (directory / MARKER).write_text(json.dumps({
        'format': 'gpu-rent-jupyter-e2e-v1', 'run_id': run_id,
        'namespace': 'nb-' + run_id,
    }), encoding='utf-8')
    return directory


def load_jupyter_run(value):
    directory = Path(value)
    if not directory.is_absolute():
        raise ValueError('An absolute Jupyter test run directory is required')
    for entry in (directory, *directory.parents):
        if entry.is_symlink() or (hasattr(entry, 'is_junction') and entry.is_junction()):
            raise ValueError('Test paths cannot contain links or junctions')
    try:
        marker_path = directory / MARKER
        if marker_path.is_symlink() or marker_path.stat().st_size > 1024:
            raise ValueError('Invalid marker file')
        marker = json.loads(marker_path.read_text(encoding='utf-8'))
        run_id = marker['run_id']
        if (marker.get('format') != 'gpu-rent-jupyter-e2e-v1'
                or uuid.UUID(hex=run_id).hex != run_id
                or marker.get('namespace') != 'nb-' + run_id
                or directory.name != 'jupyter-' + run_id):
            raise ValueError('Invalid Jupyter installation identity')
        database = directory / 'jupyter-e2e.sqlite3'
        if database.is_symlink():
            raise ValueError('Database cannot be a link')
        return marker | {'directory': directory, 'database': database}
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ValueError('A new marked Jupyter test installation is required') from exc
