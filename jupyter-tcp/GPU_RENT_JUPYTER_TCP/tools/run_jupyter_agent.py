"""Run the Host-only Agent against the registered isolated Web container."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from gpu_hosts.jupyter_agent import JupyterAgent,HTTPSAgentTransport
from gpu_hosts.jupyter_executor import JupyterDockerExecutor
from gpu_hosts.jupyter_journal import Journal
from gpu_hosts.workspace_store import protected_directory,load_or_create_key,_not_link
from tools.jupyter_deploy import load_prepared,registered_executor


def load_host(directory,*,watchdog=False):
    data=load_prepared(directory); root=Path(directory)
    private=protected_directory(root/'host-agent')
    key=load_or_create_key(private/'journal.key')
    journal=Journal(private/'journal',key,data['namespace'])
    token_path=root/'secrets'/('watchdog.key' if watchdog else 'agent.key')
    _not_link(token_path)
    token=token_path.read_bytes()
    transport=HTTPSAgentTransport(data['origin'],1,token,root/'host-ca/ca.crt',watchdog_only=watchdog)
    return data,private,journal,transport


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--run-dir',type=Path,required=True)
    parser.add_argument('--once',action='store_true'); options=parser.parse_args()
    data,private,journal,transport=load_host(options.run_dir)
    resources=json.loads((options.run_dir/'resources.json').read_text())
    import docker
    client=docker.from_env(timeout=5)
    executor=registered_executor(client,options.run_dir)
    agent=JupyterAgent(transport,executor,journal,private/'checkpoints',journal.root/'watchdog.json')
    try:
        while True:
            try:
                value=agent.poll()
                if value is not None: print(json.dumps({'operation':value}),flush=True)
            except Exception as exc:
                print(json.dumps({'error_type':type(exc).__name__,'status':'retrying'}),flush=True)
            if options.once: return 0
            time.sleep(2)
    except KeyboardInterrupt: return 0
    finally: client.close()


if __name__=='__main__': raise SystemExit(main())
