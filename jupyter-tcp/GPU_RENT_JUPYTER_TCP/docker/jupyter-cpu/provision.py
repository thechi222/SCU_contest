"""Fixed private configuration reader. No user-supplied Docker arguments."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from urllib.parse import urlsplit


def validate_config(value):
    keys = {'token', 'hostname', 'origin', 'runtime_id', 'rental_id', 'deadline'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('Invalid private runtime configuration')
    runtime = value['runtime_id']
    if (not isinstance(runtime, str) or not re.fullmatch(r'[a-f0-9]{32}', runtime)
            or type(value['rental_id']) is not int or value['rental_id'] <= 0
            or not isinstance(value['token'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', value['token'])
            or value['hostname'] != runtime + '.nb.localhost'
            or type(value['deadline']) not in (int, float)
            or not time.time() < value['deadline'] <= time.time() + 18000):
        raise ValueError('Invalid private runtime configuration')
    try:
        origin = urlsplit(value['origin'])
        if (origin.scheme != 'https' or origin.hostname != value['hostname']
                or origin.username or origin.password or origin.path or origin.query or origin.fragment
                or origin.port is None or not 1 <= origin.port <= 65535):
            raise ValueError('Invalid public runtime origin')
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid public runtime origin') from exc
    return value


def load_config(directory=Path('/run/jupyter')):
    for name in ('config.ready', 'config.json'):
        path = directory / name
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 65532
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 4096):
                raise ValueError('Private runtime configuration is not protected')
            raw = os.read(descriptor, 4097)
        finally:
            os.close(descriptor)
        if name == 'config.json':
            return validate_config(json.loads(raw))
    raise ValueError('Runtime configuration is absent')


def main():
    # One newline-terminated record: named pipes do not support half-close.
    # No EOF read, traceback, echo, environment variable or argv contains a token.
    try:
        raw = sys.stdin.buffer.readline(4097)
        if len(raw) > 4096 or not raw.endswith(b'\n') or os.geteuid() != 65532:
            raise ValueError('Invalid input')
        record = validate_config(json.loads(raw))
        directory = Path('/run/jupyter')
        for name, value in (('config.json', json.dumps(record).encode()), ('config.ready', b'1')):
            fd = os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as output:
                output.write(value)
                output.flush()
                os.fsync(output.fileno())
        print('ok', flush=True)
        return 0
    except Exception:
        print('denied', flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
