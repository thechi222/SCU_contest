"""Fixed in-image probes. Never output auth tokens or arbitrary response text."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import stat
import sys
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _config():
    spec = importlib.util.spec_from_file_location('private_provision', Path(__file__).with_name('provision.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.load_config()


def health():
    config = _config()
    request = Request('http://127.0.0.1:8888/api/kernels', headers={
        'Authorization': 'token ' + config['token'], 'Host': config['hostname'],
    })
    with build_opener(NoRedirect()).open(request, timeout=1) as response:
        data = response.read(262145)
        return response.status == 200 and len(data) <= 262144 and isinstance(json.loads(data), list)


def security():
    status = {}
    for line in Path('/proc/self/status').read_text().splitlines():
        key, _, value = line.partition(':')
        if key in ('Seccomp', 'NoNewPrivs'):
            status[key] = int(value.strip())
        elif key in ('CapEff', 'CapPrm', 'CapBnd', 'CapAmb'):
            status[key] = int(value.strip(), 16)
    workspace, info = os.statvfs('/workspace'), os.stat('/workspace')
    routes = Path('/proc/net/route').read_text().splitlines()[1:]
    no_default = not any(row.split()[1] == '00000000' for row in routes if len(row.split()) > 1)
    targets = [('1.1.1.1', 443), ('169.254.169.254', 80), ('192.0.2.1', 443)]
    try:
        host_addresses = {row[4][0] for row in socket.getaddrinfo('host.docker.internal', None, socket.AF_INET)}
    except socket.gaierror:
        host_addresses = set()
    for address in host_addresses:
        targets.extend((address, port) for port in (22, 80, 443, 2375, 2376, 8000, 8108, 8443, 3389))
    denied = True
    for host, port in targets:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                denied = False
        except OSError:
            pass
    return status | {
        'uid': os.getuid(), 'gid': os.getgid(), 'euid': os.geteuid(), 'egid': os.getegid(),
        'workspace_bytes': workspace.f_blocks * workspace.f_frsize,
        'workspace_inodes': workspace.f_files, 'workspace_uid': info.st_uid,
        'workspace_mode': stat.S_IMODE(info.st_mode),
        'no_default_route': no_default, 'egress_denied': denied,
    }


def main():
    try:
        if sys.argv[1:] == ['--health']:
            ok = health()
            print(json.dumps({'ok': ok}))
            return 0 if ok else 1
        if sys.argv[1:] == ['--security']:
            print(json.dumps(security(), sort_keys=True))
            return 0
    except Exception:
        pass
    print('{"ok":false}')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
