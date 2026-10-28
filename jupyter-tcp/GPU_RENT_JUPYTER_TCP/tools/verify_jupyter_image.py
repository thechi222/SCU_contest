"""Private image qualification only: network=none, no Rental/ready/host ports.

This is intentionally not a deployed JupyterExecutor run. Engine>=28 remains
mandatory for all Rental runtimes. Test containers and images are retained.
"""
import argparse
import json
from pathlib import Path
import re
import secrets
import sys
import time
import uuid

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from gpu_hosts.jupyter_profile import seccomp_text
from gpu_hosts.jupyter_executor import WORKSPACE_OPTIONS
from gpu_hosts.docker_provision import provision_runtime
from tools.http_e2e_support import require_terminated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image-id', required=True)
    parser.add_argument('--evidence-dir', type=Path, required=True)
    options = parser.parse_args()
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', options.image_id):
        parser.error('Use a full immutable image ID, never a tag')
    if not options.evidence_dir.is_absolute() or options.evidence_dir.exists():
        parser.error('Use a new absolute evidence directory')
    options.evidence_dir.mkdir(parents=True, exist_ok=False)
    import docker
    from docker.types import LogConfig
    client = docker.from_env(timeout=20)
    if client.api.base_url not in ('http+docker://localnpipe', 'http+docker://localhost'):
        raise ValueError('Only a local Docker daemon may qualify an image')
    run_id = uuid.uuid4().hex
    namespace, name = 'img-' + run_id, 'gpu-rent-image-' + run_id
    token, container = secrets.token_urlsafe(32), None
    report = {'kind':'private-image-qualification', 'rental_ready':False,
              'namespace':namespace, 'image_id':options.image_id, 'engine':client.version()['Version']}
    stage, result = 'create', 1
    try:
        assert client.containers.list(all=True, filters={'label':'gpu-rent.namespace=' + namespace}) == []
        labels = {'gpu-rent.managed':'true', 'gpu-rent.namespace':namespace,
                  'gpu-rent.profile':'jupyter-image-verification', 'gpu-rent.role':'image-test'}
        container = client.containers.create(image=options.image_id, name=name, labels=labels,
            entrypoint=['python','-I','/opt/runtime/runtime.py'], command=[],
            user='65532:65532', working_dir='/workspace', network_mode='none',
            nano_cpus=1000000000, mem_limit=1073741824, memswap_limit=1073741824, pids_limit=128,
            read_only=True, privileged=False, cap_drop=['ALL'],
            security_opt=['no-new-privileges=true', 'seccomp=' + seccomp_text()],
            init=True, runtime='runc', auto_remove=False, restart_policy={'Name':'no'},
            tmpfs={'/workspace':WORKSPACE_OPTIONS,
                   '/tmp':'rw,noexec,nosuid,nodev,size=33554432,mode=1777',
                   '/home/runtime':'rw,noexec,nosuid,nodev,size=16777216,uid=65532,gid=65532,mode=0700',
                   '/run/jupyter':'rw,noexec,nosuid,nodev,size=4194304,uid=65532,gid=65532,mode=0700'},
            log_config=LogConfig(type='json-file', config={'max-size':'1m','max-file':'2'}))
        report['container_id'] = container.id
        stage = 'start'
        container.start()
        stage = 'os_surface'
        # Actual image bytes, not a Dockerfile/scan-ignore assertion. Keep dpkg
        # metadata intact so source-package findings remain visible to scanners.
        surface = container.exec_run(['python','-I','-c', '''
import json, os, sqlite3, stat
from pathlib import Path
unsafe = []
archive_tar = []
for root, dirs, files in os.walk('/usr', followlinks=False):
    for name in files:
        path = Path(root) / name
        mode = path.lstat().st_mode
        if stat.S_ISREG(mode) and mode & 0o6000:
            unsafe.append(str(path))
        if str(path).endswith('/Archive/Tar.pm'):
            archive_tar.append(str(path))
tools = [p for p in ('/usr/bin/infocmp', '/usr/bin/mount', '/usr/bin/umount',
    '/usr/bin/nsenter', '/usr/lib/systemd/systemd-homed') if Path(p).exists()]
result = dict(setid_files=unsafe, privileged_tools=tools, perl_archive_tar=archive_tar,
    sqlite_version=sqlite3.sqlite_version)
print(json.dumps(result), flush=True)
raise SystemExit(1 if unsafe or tools or archive_tar or sqlite3.sqlite_version_info < (3, 42, 0) else 0)
'''])
        report['os_surface_exit_code'] = surface.exit_code
        report['os_surface_output'] = surface.output.decode(errors='replace')[:3000]
        report['os_surface'] = json.loads(surface.output.splitlines()[0])
        if surface.exit_code != 0:
            raise RuntimeError('Image has an unreviewed OS attack surface')
        stage = 'provision'
        provision_runtime(client.api, container.id, {'token':token, 'runtime_id':run_id, 'rental_id':7,
            'hostname':run_id + '.nb.localhost', 'origin':f'https://{run_id}.nb.localhost:8443',
            'deadline':time.time() + 3600})
        stage = 'authenticated_health'
        deadline = time.monotonic() + 90
        while True:
            probe = container.exec_run(['python','-I','/opt/runtime/probe.py','--health'])
            if probe.exit_code == 0:
                break
            container.reload()
            if not container.attrs['State'].get('Running') or time.monotonic() >= deadline:
                raise RuntimeError('Image authenticated health failed')
            time.sleep(0.3)
        container.reload()
        host = container.attrs['HostConfig']
        assert not host.get('PortBindings') and host['NetworkMode'] == 'none'
        assert host['ReadonlyRootfs'] and not host['Privileged'] and host['CapDrop'] == ['ALL']
        assert host['NanoCpus'] == 1000000000 and host['Memory'] == 1073741824 and host['PidsLimit'] == 128
        assert token not in json.dumps(container.attrs['Config'])
        stage = 'actual_security'
        observed = container.exec_run(['python','-I','/opt/runtime/probe.py','--security'])
        assert observed.exit_code == 0
        security = json.loads(observed.output)
        for key, wanted in {'uid':65532,'gid':65532,'euid':65532,'egid':65532,
                            'Seccomp':2,'NoNewPrivs':1,'CapEff':0,'CapPrm':0,'CapBnd':0,'CapAmb':0,
                            'workspace_bytes':67108864,'workspace_inodes':8192,
                            'workspace_uid':65532,'workspace_mode':448,
                            'no_default_route':True,'egress_denied':True}.items():
            assert security.get(key) == wanted, 'Image process/storage security differs'
        report['security'] = security
        stage = 'python_kernel_and_html'
        probe = container.exec_run(['python','-I','/opt/runtime/check_kernel.py'])
        if probe.exit_code != 0:
            # Fixed script output only; redact the secret even on qualification failure.
            report['probe_error'] = probe.output.decode(errors='replace').replace(token, '[secret]')[-2000:]
            raise RuntimeError('Image kernel/page qualification failed')
        proof = json.loads(probe.output)
        assert proof.get('python_executed') is True and proof.get('html_token_absent') is True
        report['kernel_proof'] = proof
        stage = 'logs'
        raw_logs = container.logs(tail=200)
        assert token.encode() not in raw_logs, 'Token leaked in runtime logs'
        report.update(passed=True, scope='Image-only CPU kernel and localhost-in-container probes')
        result = 0
    except Exception as exc:
        report.update(passed=False, failed_stage=stage, error_type=type(exc).__name__)
        if hasattr(exc, 'explanation'):
            report['engine_error'] = str(exc.explanation).replace(token, '[secret]')[:2000]
        if container is not None:
            try:
                report['redacted_runtime_log'] = container.logs(tail=60).decode(errors='replace').replace(token,'[secret]')[-4000:]
            except Exception:
                pass
    finally:
        if container is not None:
            try:
                container.reload()
                owned = container.attrs.get('Config', {}).get('Labels') or {}
                if owned.get('gpu-rent.namespace') != namespace or container.name != name:
                    raise ValueError('Image-test container ownership changed')
                container.stop(timeout=10)
                report['terminated'] = require_terminated(container)
                report['retained_container'] = container.id
            except Exception as exc:
                report['stop_error_type'] = type(exc).__name__
                result = 1
        client.close()
        (options.evidence_dir / 'summary.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({k:report.get(k) for k in ('passed','failed_stage','container_id','retained_container')}))
    return result


if __name__ == '__main__':
    raise SystemExit(main())
