"""Opt-in local HTTPS Web container settings. Never falls back to original DB."""
from copy import deepcopy
import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from tools.jupyter_support import load_jupyter_run
from gpu_hosts.workspace_store import protected_directory, _not_link

try:
    _run = load_jupyter_run(os.environ.get('GPU_JUPYTER_RUN_DIR', ''))
    _secrets = Path(os.environ.get('GPU_JUPYTER_SECRETS_DIR', str(_run['directory'] / 'secrets')))
    if not _secrets.is_dir():
        raise ValueError('Missing private secrets')
    protected_directory(_secrets)
    def _read_key(name):
        path = _secrets / name
        _not_link(path)
        if path.stat().st_size != 32:
            raise ValueError('Invalid private key')
        return path.read_bytes()
    _django_key, _master_key, _agent_key, _watchdog_key = (_read_key(name) for name in ('django.key', 'web.key', 'agent.key','watchdog.key'))
except (OSError, ValueError) as exc:
    raise ImproperlyConfigured('A marked Jupyter test run with private secrets is required') from exc

# Pass the pathname, never the key, to the shared base settings loader.
os.environ['DJANGO_SECRET_KEY_FILE'] = str(_secrets / 'django.key')
from .settings import *  # noqa: E402,F403

SECRET_KEY = _django_key.hex()
DEBUG = False
INSTALLED_APPS = [*INSTALLED_APPS, 'notebooks']
DATABASES = deepcopy(DATABASES)
DATABASES['default']['NAME'] = _run['database']
DATABASES['default']['TEST'] = {'NAME': _run['directory'] / 'jupyter-unit-tests.sqlite3'}
ROOT_URLCONF = 'config.jupyter_urls'
ASGI_APPLICATION = 'config.jupyter_asgi.application'
GPU_ENABLE_DOCKER_REPORTS = False
GPU_JUPYTER_ENABLED = True
GPU_DOCKER_NAMESPACE = _run['namespace']
GPU_AGENT_TOKENS = {'1': _agent_key.hex()}
GPU_WATCHDOG_TOKENS = {'1':_watchdog_key.hex()}
GPU_AGENT_HEARTBEAT_SECONDS = 30
JUPYTER_MASTER_KEY = _master_key
GPU_JUPYTER_SECRETS_DIR = _secrets
JUPYTER_RUN_DIR = _run['directory']
JUPYTER_WORKSPACE_ROOT = _run['directory'] / 'snapshots'
JUPYTER_PLATFORM_ORIGIN = os.environ.get('JUPYTER_PLATFORM_ORIGIN', 'https://127.0.0.1:8443')
_origin = urlsplit(JUPYTER_PLATFORM_ORIGIN)
if (_origin.scheme != 'https' or _origin.hostname != '127.0.0.1' or _origin.path
        or _origin.username or _origin.password or _origin.query or _origin.fragment
        or _origin.port is None or not 1 <= _origin.port <= 65535):
    raise ImproperlyConfigured('Jupyter platform requires an exact HTTPS loopback origin')
JUPYTER_PUBLIC_PORT = _origin.port
ALLOWED_HOSTS = ['127.0.0.1', '.nb.localhost', 'testserver']
SESSION_COOKIE_NAME = '__Host-platform-session'
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Strict'
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_NAME = '__Host-platform-csrf'
CSRF_COOKIE_SECURE = True
CSRF_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_DOMAIN = None
SECURE_REFERRER_POLICY = 'no-referrer'
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
# TLS is terminated by this ASGI server, not by untrusted forwarding headers.
SECURE_PROXY_SSL_HEADER = None
DATA_UPLOAD_MAX_MEMORY_SIZE = 16384
FILE_UPLOAD_MAX_MEMORY_SIZE = 16384
