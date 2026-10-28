"""Reviewed CPU-only policy. Safe to import in Web: no Docker dependency."""
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import uuid

PROFILE = 'jupyter-cpu-v1'
FRAMEWORK = 'jupyter_cpu'
CPU = 1_000_000_000
MEMORY = 1_073_741_824
PIDS = 128
WORKSPACE_BYTES = 67_108_864
WORKSPACE_INODES = 8192
SECCOMP_SHA256 = '01536f1d1df938ae611eba20d6349e0de7a99b6ecdee1549427a0b01b8301e28'
PACKAGES = {'jupyterlab': '4.6.4', 'jupyter_server': '2.21.1', 'ipykernel': '7.4.0'}
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = PROJECT_ROOT / 'docker/jupyter-cpu/approved-profile.json'
SOURCE_FILES = (
    'docker/jupyter-cpu/Dockerfile', 'docker/jupyter-cpu/requirements.lock',
    'docker/jupyter-cpu/runtime.py', 'docker/jupyter-cpu/provision.py',
    'docker/jupyter-cpu/probe.py', 'docker/jupyter-cpu/check_kernel.py',
    'notebooks/kernel_protocol.py', 'docker/security/seccomp.json',
)


@dataclass(frozen=True)
class RuntimeState:
    container_id: str
    runtime_id: str
    upstream: str
    token: str = field(repr=False)
    healthy: bool = False
    evidence: dict = field(default_factory=dict)


def validate_engine(info):
    version = info.get('ServerVersion', '')
    match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', version)
    if info.get('OSType') != 'linux' or not match or tuple(map(int, match.groups())) < (28, 0, 0):
        raise ValueError('Jupyter deployment requires Linux Docker Engine >=28.0.0; no override')


def runtime_identity(namespace, rental_id, runtime_id):
    if not isinstance(namespace, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', namespace):
        raise ValueError('Invalid installation namespace')
    if type(rental_id) is not int or rental_id <= 0:
        raise ValueError('Rental ID must be a positive integer')
    if not isinstance(runtime_id, str) or not re.fullmatch(r'[a-f0-9]{32}', runtime_id):
        raise ValueError('Runtime ID must be a UUID hex')
    uuid.UUID(hex=runtime_id)
    return f'gpu-rent-{namespace}-{rental_id}', {
        'gpu-rent.managed': 'true', 'gpu-rent.namespace': namespace,
        'gpu-rent.rental-id': str(rental_id), 'gpu-rent.runtime-id': runtime_id,
        'gpu-rent.profile': PROFILE,
    }


def source_digest(root=PROJECT_ROOT):
    digest = hashlib.sha256()
    for relative in SOURCE_FILES:
        digest.update(relative.encode() + b'\0')
        digest.update((root / relative).read_bytes())
        digest.update(b'\0')
    return digest.hexdigest()


def load_profile(path=PROFILE_PATH):
    """Only a locally reviewed immutable image; missing approval is a hard stop."""
    try:
        path = Path(path)
        if path.stat().st_size > 8192 or path.is_symlink():
            raise ValueError('Invalid profile manifest')
        data = json.loads(path.read_text(encoding='utf-8'))
        if (data.get('format') != 'gpu-rent-approved-image-v1'
                or data.get('profile') != PROFILE
                or data.get('packages') != PACKAGES
                or not re.fullmatch(r'sha256:[a-f0-9]{64}', data.get('image_id', ''))
                or data.get('seccomp_sha256') != SECCOMP_SHA256
                or data.get('source_sha256') != source_digest()
                or data.get('audit') != {'python': 'pass', 'os': 'pass'}):
            raise ValueError('Image is not approved for this exact runtime source')
        return data
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError('A reviewed fixed Jupyter image manifest is required') from exc


def seccomp_text():
    raw = (PROJECT_ROOT / 'docker/security/seccomp.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != SECCOMP_SHA256:
        raise ValueError('seccomp profile differs from reviewed upstream bytes')
    parsed = json.loads(raw)
    if parsed.get('defaultAction') != 'SCMP_ACT_ERRNO':
        raise ValueError('seccomp must deny unknown syscalls')
    return raw.decode('utf-8')
