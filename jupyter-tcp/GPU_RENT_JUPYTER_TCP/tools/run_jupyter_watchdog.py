"""Run separately from Agent; Ctrl+C does not change any recorded deadline."""
import argparse
from pathlib import Path
import sys
import time
PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from gpu_hosts.jupyter_watchdog import Watchdog
from gpu_hosts.jupyter_stop_executor import JupyterStopExecutor
from gpu_hosts.workspace_store import exclusive_lock,StoreBusy
from tools.run_jupyter_agent import load_host


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--run-dir',type=Path,required=True)
    options=parser.parse_args()
    data,private,journal,transport=load_host(options.run_dir,watchdog=True)
    import docker
    client=docker.from_env(timeout=5)
    executor=JupyterStopExecutor(namespace=data['namespace'],client=client)
    watchdog=Watchdog(executor,journal,journal.root/'watchdog.json',transport,checkpoint_root=private/'checkpoints')
    try:
        with exclusive_lock(journal.root/'.watchdog-lock'):
            while True:
                try: watchdog.tick()
                except StoreBusy: pass
                except Exception: pass  # Deadline enforcement retried locally, no credential logs.
                time.sleep(1)
    except KeyboardInterrupt: return 0
    finally: client.close()


if __name__=='__main__': raise SystemExit(main())
