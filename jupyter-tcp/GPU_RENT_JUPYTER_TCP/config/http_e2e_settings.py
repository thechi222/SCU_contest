"""Opt-in real-HTTP settings. Never fall back to the normal db.sqlite3."""

from copy import deepcopy
from .settings import *  # noqa: F403
from tools.http_e2e_support import isolated_database, read_run_marker

DATABASES = deepcopy(DATABASES)
DATABASES['default']['NAME'] = isolated_database(BASE_DIR, os.environ)
DATABASES['default']['TEST'] = {
    'NAME': DATABASES['default']['NAME'].parent / 'django-unit-tests.sqlite3',
}
GPU_DOCKER_NAMESPACE = read_run_marker(DATABASES['default']['NAME'].parent)['namespace']
GPU_ENABLE_DOCKER_REPORTS = False
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
DEBUG = False
