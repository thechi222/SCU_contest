"""Verify real Django HTTP + Scheduler + Agent processes against local Docker.

Always creates a new marked database directory. Retains test data and stopped
containers; never removes images, volumes, containers or an existing database.
"""

import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import traceback
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.http_e2e_support import create_run_directory, file_hash, read_run_marker, require_terminated


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def process_options():
    return {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}


class Verification:
    def __init__(self, run, env, base_url, executor):
        self.run, self.env, self.base_url, self.executor = run, env, base_url, executor
        self.children = []
        self.results, self.states, self.commands, self.termination_checks = [], [], [], []
        self.cookies = CookieJar()
        self.web = build_opener(ProxyHandler({}), HTTPCookieProcessor(self.cookies))
        from django.contrib.auth import get_user_model
        from gpu_hosts.models import GPUDevice, GPUHost
        self.user = get_user_model().objects.create_user('http-e2e-user', password=env['GPU_HTTP_E2E_PASSWORD'])
        self.host = GPUHost.objects.create(owner=self.user, name='HTTP CPU test host', sharing_enabled=True)
        require(self.host.pk == 1, 'Runner requires a brand-new database, not existing application data')
        self.gpu = GPUDevice.objects.create(host=self.host, gpu_index=0, name='CPU placeholder (not a GPU)',
                                            vram_gb=16, is_enabled=True)

    def command(self, label, *arguments, expected=0):
        result = subprocess.run([sys.executable, str(ROOT / 'manage.py'), *arguments,
                                 '--settings=config.http_e2e_settings'], cwd=ROOT, env=self.env,
                                text=True, capture_output=True, timeout=60, **process_options())
        output = result.stdout + result.stderr
        for key in ('GPU_AGENT_TOKEN', 'GPU_HTTP_E2E_PASSWORD', 'DJANGO_SECRET_KEY'):
            output = output.replace(self.env[key], '[redacted]')
        (self.run / f'{label}.log').write_text(output, encoding='utf-8')
        self.commands.append({'label': label, 'command': list(arguments), 'exit_code': result.returncode})
        require(result.returncode == expected, f'{label}: expected exit {expected}, got {result.returncode}; see log')
        return output

    def form(self, path, data):
        self.web.open(self.base_url + path, timeout=10).close()
        csrf = next(cookie.value for cookie in self.cookies if cookie.name == 'csrftoken')
        request = Request(self.base_url + path,
                          data=urlencode(data | {'csrfmiddlewaretoken': csrf}).encode(),
                          headers={'Referer': self.base_url + path})
        with self.web.open(request, timeout=10) as response:
            require(response.status == 200, f'Form {path} failed')
            return response.geturl()

    def rental(self):
        from rentals.models import Rental
        location = self.form('/rentals/', {'framework': 'pytorch', 'min_vram_gb': 8, 'duration_minutes': 60})
        rental = Rental.objects.latest('pk')
        require(str(rental.pk) in location, 'Rental POST did not redirect to its detail page')
        self.state(rental, 'created-via-real-http', 'queued')
        return rental

    def state(self, rental, label, expected):
        rental.refresh_from_db()
        item = {'rental_id': rental.pk, 'stage': label, 'status': rental.status,
                'assigned_gpu_id': rental.assigned_gpu_id, 'container_id': rental.container_id,
                'claim_id': str(rental.agent_claim_id) if rental.agent_claim_id else None,
                'started_at': str(rental.started_at) if rental.started_at else None,
                'ended_at': str(rental.ended_at) if rental.ended_at else None,
                'last_error': rental.last_error}
        self.states.append(item)
        require(rental.status == expected, f'{label}: expected {expected}, got {rental.status}')
        return item

    def schedule(self, rental, label):
        self.command(label, 'schedule_rentals')
        self.state(rental, label, 'starting')
        require(rental.assigned_gpu_id == self.gpu.pk, 'Wrong placeholder allocated')

    def containers(self, rental_id=None):
        labels = [f'gpu-rent.namespace={self.executor.namespace}']
        if rental_id is not None:
            labels.append(f'gpu-rent.rental-id={rental_id}')
        return self.executor.client.containers.list(all=True, filters={'label': labels})

    def agent(self, label, scenario, wait=True):
        evidence = self.run / f'{label}.json'
        log = (self.run / f'{label}.log').open('w', encoding='utf-8')
        process = subprocess.Popen([sys.executable, str(ROOT / 'tools/http_e2e_agent.py'),
                                    '--base-url', self.base_url, '--host-id', str(self.host.pk),
                                    '--scenario', scenario, '--evidence', str(evidence)],
                                   cwd=ROOT, env=self.env, stdout=log, stderr=subprocess.STDOUT,
                                   **process_options())
        self.children.append((process, log))
        if not wait:
            return process, evidence
        return self.finish_agent(process, evidence)

    def finish_agent(self, process, evidence):
        require(process.wait(timeout=60) == 0, f'Agent fixture failed; see {evidence.stem}.log')
        events = json.loads(evidence.read_text(encoding='utf-8'))
        return events

    def check_snapshot(self, events, rental):
        snapshot = next(event for event in events if event['event'] == 'healthy_container_before_report')
        inspect, config = snapshot['inspect'], snapshot['config']
        require(inspect['Name'] == f'/gpu-rent-{self.executor.namespace}-{rental.pk}', 'Wrong container name')
        require(config['Labels'] == {
            'gpu-rent.managed': 'true', 'gpu-rent.namespace': self.executor.namespace,
            'gpu-rent.rental-id': str(rental.pk), 'gpu-rent.profile': 'cpu-smoke-v1',
        }, 'Unexpected container labels')
        limits = inspect['HostConfig']
        for key, expected in {'NanoCpus': 500_000_000, 'Memory': 268_435_456,
                              'MemorySwap': 268_435_456, 'PidsLimit': 64,
                              'ReadonlyRootfs': True, 'Privileged': False,
                              'NetworkMode': 'none', 'Runtime': 'runc', 'CapDrop': ['ALL']}.items():
            require(limits[key] == expected, f'Unexpected resource/security setting: {key}')
        require(not limits.get('PortBindings') and not limits.get('Binds') and not inspect['Mounts'], 'Host exposure')
        require(not limits.get('DeviceRequests') and not limits.get('Devices'), 'Unexpected devices')
        require(config['User'] == '65532:65532', 'Container must be non-root')
        require('no-new-privileges:true' in limits['SecurityOpt'], 'Missing no-new-privileges')
        require(inspect['State']['Health']['Status'] == 'healthy', 'Real healthcheck did not pass')
        require(snapshot['probe_exit_code'] == 0 and snapshot['probe'] == {
            'uid': 65532, 'health': {'status': 'ok', 'runtime': 'cpu-smoke'},
        }, 'Container HTTP probe failed')
        return snapshot['container_id']

    def check_rejection(self, events):
        reports = [event for event in events if event.get('endpoint') == 'report']
        require([event['status'] for event in reports] == [400, 200], 'Expected actual HTTP 400 then failure report 200')
        require(reports[0]['request'].get('runtime_mode') == 'docker', 'Expected Docker runtime report')
        return reports[1]

    def observe_terminated(self, rental, stage):
        containers = self.containers(rental.pk)
        require(len(containers) == 1, 'Expected exactly one retained rental container')
        target = containers[0]
        self.executor._check_owned(rental.pk, target)
        state = require_terminated(target)
        self.termination_checks.append({'rental_id': rental.pk, 'container_id': target.id,
                                        'stage': stage, 'state': state})

    def normal_trace(self):
        rental = self.rental()
        self.schedule(rental, 'normal-schedule')
        events = self.agent('normal-agent', 'observe')
        self.check_snapshot(events, rental)
        require(self.check_rejection(events)['request']['stopped'] is True, 'Stop not confirmed')
        self.state(rental, 'ready-refused-and-stop-confirmed', 'failed')
        require(rental.started_at is None and rental.ended_at is not None, 'Incorrect rental timing')
        self.observe_terminated(rental, 'normal-before-cleanup')
        require('No job' in self.command('normal-repeat-agent', 'run_docker_agent', '--host-id', '1',
                                       '--base-url', self.base_url), 'Repeated Agent should receive 204')
        self.observe_terminated(rental, 'normal-after-repeat')

    def vanilla_command(self):
        rental = self.rental()
        self.schedule(rental, 'vanilla-schedule')
        output = self.command('vanilla-agent', 'run_docker_agent', '--host-id', '1',
                              '--base-url', self.base_url, expected=1)
        require('Report returned 400' in output, 'Expected unchanged CLI to report closed ready gate')
        self.state(rental, 'vanilla-cli-ready-refused', 'failed')
        self.observe_terminated(rental, 'vanilla-before-cleanup')

    def startup_exit(self):
        rental = self.rental()
        self.schedule(rental, 'startup-schedule')
        events = self.agent('startup-agent', 'startup-exit')
        require(any(event['event'] == 'startup_process_killed' for event in events), 'Fault did not run')
        reports = [event for event in events if event.get('endpoint') == 'report']
        require(len(reports) == 1 and reports[0]['status'] == 200
                and reports[0]['request']['success'] is False
                and reports[0]['request']['stopped'] is True, 'Startup failure was not safely reported')
        self.state(rental, 'startup-health-failed-stop-confirmed', 'failed')
        self.observe_terminated(rental, 'startup-before-cleanup')
        self.command('startup-repeat-agent', 'run_docker_agent', '--host-id', '1', '--base-url', self.base_url)
        require(len(self.containers(rental.pk)) == 1, 'Repeated Agent recreated failed container')

    def stop_failure(self):
        rental = self.rental()
        self.schedule(rental, 'stop-schedule')
        events = self.agent('stop-agent', 'stop-request-error')
        container_id = self.check_snapshot(events, rental)
        require(self.check_rejection(events)['request']['stopped'] is False, 'Stop fault did not retain reservation')
        require(any(event['event'] == 'real_engine_stop_error'
                    and 'invalid-http-e2e-timeout' in event['error'] for event in events),
                'Expected actual Engine API error caused by the injected stop query')
        self.state(rental, 'engine-stop-request-rejected', 'stopping')
        require(rental.container_id == container_id and rental.ended_at is None, 'Lost reservation or identity')
        next_rental = self.rental()
        self.command('blocked-schedule', 'schedule_rentals')
        self.state(next_rental, 'gpu-still-reserved', 'queued')
        retry = self.agent('failed-stop-repeat-agent', 'stop-request-error')
        require(any(event['event'] == 'real_engine_stop_error'
                    and 'invalid-http-e2e-timeout' in event['error'] for event in retry),
                'Stop retry did not exercise the injected Engine failure')
        self.state(rental, 'failed-stop-retry', 'stopping')
        require(len(self.containers(rental.pk)) == 1, 'Stop retry created a duplicate')
        target = self.executor.client.containers.get(container_id)
        self.executor._check_owned(rental.pk, target)
        require(target.attrs['State']['Running'] is True, 'Failed stop must not imply the container terminated')
        self.command('stop-recovery-agent', 'run_docker_agent', '--host-id', '1', '--base-url', self.base_url)
        self.state(rental, 'normal-stop-confirmed', 'failed')
        self.observe_terminated(rental, 'before-reassigning-placeholder')
        self.schedule(next_rental, 'released-only-after-confirmed-stop')
        self.command('next-rental-agent', 'run_docker_agent', '--host-id', '1', '--base-url', self.base_url, expected=1)
        self.state(next_rental, 'next-rental-cleaned', 'failed')
        self.observe_terminated(next_rental, 'next-rental-before-cleanup')

    def duplicate_agents(self):
        rental = self.rental()
        self.schedule(rental, 'duplicate-schedule')
        process, evidence = self.agent('held-agent', 'hold-claim', wait=False)
        deadline = time.monotonic() + 15
        while True:
            try:
                events = json.loads(evidence.read_text(encoding='utf-8'))
                if any(event['event'] == 'claim_held' for event in events):
                    break
            except (OSError, ValueError):
                pass
            require(process.poll() is None and time.monotonic() < deadline, 'Agent did not hold a real HTTP claim')
            time.sleep(0.1)
        original_claim = self.state(rental, 'real-http-claim-held', 'starting')['claim_id']
        for number in range(2):
            output = self.command(f'duplicate-poll-{number}', 'run_docker_agent', '--host-id', '1', '--base-url', self.base_url)
            require('No job' in output, 'Duplicate Agent received a start twice')
        self.command('duplicate-reschedule', 'schedule_rentals')
        require(self.state(rental, 'duplicate-polls-retain-start', 'starting')['claim_id'] == original_claim, 'Claim changed')
        require(not self.containers(rental.pk), 'Duplicate Agent started a claimed container')
        (self.run / 'release-claim').write_text('continue', encoding='utf-8')
        events = self.finish_agent(process, evidence)
        self.check_snapshot(events, rental)
        self.check_rejection(events)
        self.state(rental, 'original-agent-completed', 'failed')
        self.observe_terminated(rental, 'held-agent-before-cleanup')

    def cleanup(self):
        for process, log in self.children:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            log.close()
        for target in self.containers():
            rental_id = int(target.labels['gpu-rent.rental-id'])
            self.executor._check_owned(rental_id, target)
            if target.attrs['State'].get('Paused'):
                target.unpause()
            self.executor.stop(rental_id, target.id)
        return [{'id': item.id, 'name': item.name, 'status': item.status} for item in self.containers()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs-dir', type=Path, default=ROOT / 'work')
    parser.add_argument('--protected-db', type=Path, default=ROOT / 'db.sqlite3')
    args = parser.parse_args()
    run = create_run_directory(args.runs_dir)
    marker = read_run_marker(run)
    protected = args.protected_db.resolve()
    before_hash = file_hash(protected)
    env = os.environ.copy()
    token, password = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    env.update(GPU_HTTP_E2E_RUN_DIR=str(run), DJANGO_SETTINGS_MODULE='config.http_e2e_settings',
               DJANGO_SECRET_KEY=secrets.token_urlsafe(50), DJANGO_DEBUG='0',
               GPU_AGENT_TOKENS=json.dumps({'1': token}), GPU_AGENT_TOKEN=token,
               GPU_HTTP_E2E_PASSWORD=password, PYTHONDONTWRITEBYTECODE='1',
               NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')
    os.environ.update(env)
    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from django.db import connections
    from gpu_hosts.agent_worker import HTTPAgentTransport
    from gpu_hosts.executors import DockerExecutor
    require(settings.GPU_ENABLE_DOCKER_REPORTS is False, 'Docker ready gate must remain closed')
    require(Path(settings.DATABASES['default']['NAME']).resolve() != protected, 'Protected DB selected')
    executor, server, verification, server_log = None, None, None, None
    summary = {'run_dir': str(run), 'database': str(settings.DATABASES['default']['NAME']),
               'namespace': marker['namespace'], 'protected_db': str(protected),
               'protected_db_hash_before': before_hash, 'results': []}
    def inventory(client):
        import hashlib
        return {'containers': sorted(item.id for item in client.containers.list(all=True)),
                'images': sorted({item.id for item in client.images.list(all=True)}),
                'volumes': sorted(hashlib.sha256(item.name.encode()).hexdigest() for item in client.volumes.list())}
    try:
        executor = DockerExecutor()
        executor.client.images.get('gpu-rent/cpu-smoke:1')  # Never build, pull or retag.
        require(not executor.client.containers.list(all=True, filters={'label': f'gpu-rent.namespace={marker["namespace"]}'}),
                'Fresh namespace already contains containers')
        summary['docker_before'] = inventory(executor.client)
        with (run / 'migrate.log').open('w', encoding='utf-8') as log:
            call_command('migrate', interactive=False, stdout=log, verbosity=1)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        base_url = f'http://127.0.0.1:{port}'
        summary['base_url'] = base_url
        verification = Verification(run, env, base_url, executor)
        server_log = (run / 'django-http-server.log').open('w', encoding='utf-8')
        server = subprocess.Popen([sys.executable, str(ROOT / 'manage.py'), 'runserver', f'127.0.0.1:{port}',
                                   '--noreload', '--settings=config.http_e2e_settings'], cwd=ROOT, env=env,
                                  stdout=server_log, stderr=subprocess.STDOUT, **process_options())
        summary['server_pid'] = server.pid
        deadline = time.monotonic() + 20
        while True:
            try:
                verification.web.open(base_url + '/accounts/login/', timeout=1).close()
                break
            except OSError:
                require(server.poll() is None and time.monotonic() < deadline, 'Django server did not start')
                time.sleep(0.1)
        transport = HTTPAgentTransport(base_url, verification.host.pk, token)
        wrong = HTTPAgentTransport(base_url, verification.host.pk, 'wrong-test-token')
        require(wrong.post('heartbeat', {})[0] == 403, 'Wrong token was accepted')
        require(transport.post('heartbeat', {})[0] == 200, 'Heartbeat failed')
        require(transport.post('claim', {})[0] == 204, 'Empty queue should return 204')
        verification.results.append({'name': 'real-http-auth-heartbeat-empty-claim', 'status': 'passed'})
        verification.form('/accounts/login/', {'username': 'http-e2e-user', 'password': password})
        scenarios = [('ready-rejection-and-inspect', verification.normal_trace),
                     ('unchanged-agent-command', verification.vanilla_command),
                     ('real-startup-process-exit', verification.startup_exit),
                     ('injected-stop-request-engine-error-and-recovery', verification.stop_failure),
                     ('duplicate-agent-processes', verification.duplicate_agents)]
        for name, scenario in scenarios:
            scenario()
            verification.results.append({'name': name, 'status': 'passed'})
            print(f'PASS {name}', flush=True)
        summary['success'] = True
    except Exception as exc:
        summary.update(success=False, error=str(exc))
        (run / 'failure.log').write_text(traceback.format_exc(), encoding='utf-8')
        print(f'FAIL {exc}', flush=True)
    finally:
        try:
            if verification is not None:
                summary.update(results=verification.results, rental_states=verification.states,
                               commands=verification.commands, termination_checks=verification.termination_checks)
                summary['retained_containers'] = verification.cleanup()
            if executor is not None and 'docker_before' in summary:
                after = inventory(executor.client)
                summary['docker_after'] = after
                for kind, entries in summary['docker_before'].items():
                    require(set(entries).issubset(after[kind]), f'Pre-existing Docker {kind} missing')
        except Exception as exc:
            summary.update(success=False, cleanup_error=str(exc))
        finally:
            if server is not None and server.poll() is None:
                server.terminate()
                server.wait(timeout=10)
            if server_log is not None:
                server_log.close()
            connections.close_all()
            if executor is not None:
                executor.close()
        summary['protected_db_hash_after'] = file_hash(protected)
        if summary['protected_db_hash_after'] != before_hash:
            summary.update(success=False, protected_db_changed=True)
        (run / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        print(f'Evidence retained: {run}', flush=True)
    return 0 if summary.get('success') else 1


if __name__ == '__main__':
    raise SystemExit(main())
