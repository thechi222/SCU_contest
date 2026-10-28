"""Test-only observer/fault driver around the unchanged production AgentWorker.

Only the parent runner launches this with a fresh marked namespace. All
heartbeat/claim/report requests use the real HTTPAgentTransport and sockets.
There is no test hook in the production Agent command or rental HTTP API.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--host-id', required=True, type=int)
    parser.add_argument('--scenario', choices=['observe', 'startup-exit', 'stop-request-error', 'hold-claim'], required=True)
    parser.add_argument('--evidence', required=True)
    args = parser.parse_args()
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.http_e2e_settings'
    import django
    django.setup()
    from django.conf import settings
    from docker.errors import APIError
    from gpu_hosts.agent_worker import AgentTransportError, AgentWorker, HTTPAgentTransport
    from gpu_hosts.executors import DockerExecutor
    from tools.http_e2e_support import read_run_marker

    run = Path(os.environ['GPU_HTTP_E2E_RUN_DIR']).resolve()
    read_run_marker(run)
    evidence = Path(args.evidence).resolve()
    if evidence.parent != run:
        raise ValueError('Evidence must stay inside the marked run directory')
    events = []
    def record(event, **data):
        events.append({'event': event, **data})
        evidence.write_text(json.dumps(events, indent=2), encoding='utf-8')

    if settings.GPU_ENABLE_DOCKER_REPORTS is not False:
        raise RuntimeError('Docker ready gate must stay closed')
    executor = DockerExecutor()
    claimed_rental = None

    def owned(container):
        if claimed_rental is None:
            raise ValueError('No HTTP claim for this fault')
        executor._check_owned(claimed_rental, container)

    original_api_stop = executor.client.api.stop
    def traced_stop(*a, **kw):
        try:
            return original_api_stop(*a, **kw)
        except APIError as exc:
            record('real_engine_stop_error', status=exc.status_code, error=str(exc))
            raise
    executor.client.api.stop = traced_stop

    # A test-only malformed stop query produces an actual Engine HTTP error
    # (Engine 27.2.0 returns 500 for its integer parsing error).
    # Keep the SDK's numeric connection timeout; alter only the query after
    # authorization, never the container execution profile or production code.
    if args.scenario == 'stop-request-error':
        original_post = executor.client.api._post
        def faulty_stop_request(url, **kwargs):
            if url.endswith('/stop'):
                container_id = url.rsplit('/', 2)[-2]
                target = executor.client.containers.get(container_id)
                owned(target)
                kwargs['params'] = dict(kwargs.get('params') or {}, t='invalid-http-e2e-timeout')
                record('injected_invalid_stop_query', container_id=target.id)
            return original_post(url, **kwargs)
        executor.client.api._post = faulty_stop_request

    # This wraps the real start operation only in this test process. Terminating
    # its new container creates a real startup-health failure, not a fake state.
    original_start = executor.client.api.start
    if args.scenario == 'startup-exit':
        def start_then_exit(container, *a, **kw):
            result = original_start(container, *a, **kw)
            target = executor.client.containers.get(container)
            owned(target)
            target.kill()
            target.reload()
            record('startup_process_killed', container_id=target.id, state=target.attrs['State']['Status'])
            return result
        executor.client.api.start = start_then_exit

    class TraceTransport(HTTPAgentTransport):
        def post(self, endpoint, payload):
            nonlocal claimed_rental
            if endpoint == 'report' and payload.get('success') and payload.get('operation') == 'start':
                target = executor.client.containers.get(payload['container_id'])
                owned(target)
                probe = target.exec_run(['python', '-c',
                    "import os,json,urllib.request; print(json.dumps({'uid':os.getuid(),'health':json.loads(urllib.request.urlopen('http://127.0.0.1:8080/health').read())}))"])
                record('healthy_container_before_report', container_id=target.id,
                       inspect={k: target.attrs[k] for k in ('Name', 'Image', 'State', 'HostConfig', 'Mounts')},
                       config={k: target.attrs['Config'][k] for k in ('User', 'Labels', 'Image')},
                       probe_exit_code=probe.exit_code, probe=json.loads(probe.output))
            status, response = super().post(endpoint, payload)
            record('http', endpoint=endpoint, request=payload, status=status, response=response)
            if endpoint == 'claim' and status == 200:
                claimed_rental = response['rental_id']
                if args.scenario == 'hold-claim':
                    record('claim_held', rental_id=claimed_rental)
                    deadline = time.monotonic() + 40
                    while not (run / 'release-claim').exists():
                        if time.monotonic() >= deadline:
                            raise TimeoutError('Parent did not release held claim')
                        time.sleep(0.1)
            return status, response

    try:
        operation = AgentWorker(TraceTransport(args.base_url, args.host_id, os.environ['GPU_AGENT_TOKEN']), executor).run_once()
        record('worker_result', operation=operation)
    except AgentTransportError as exc:
        # The runner asserts the exact HTTP responses, state and stop result;
        # catching this expected closed-gate error does not itself mean PASS.
        record('worker_error', error=str(exc))
    finally:
        executor.close()


if __name__ == '__main__':
    main()
