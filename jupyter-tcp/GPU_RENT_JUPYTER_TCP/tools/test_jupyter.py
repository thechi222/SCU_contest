"""Portable test launcher: a fresh marked DB/namespace for every invocation."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from tools.jupyter_support import create_jupyter_run
from tools.http_e2e_support import create_run_directory
from gpu_hosts.workspace_store import protected_directory,load_or_create_key


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent',type=Path,required=True)
    parser.add_argument('--legacy',action='store_true'); parser.add_argument('--docker',action='store_true')
    parser.add_argument('labels',nargs='*'); options=parser.parse_args()
    if not options.parent.is_absolute() or options.parent.is_relative_to(PROJECT):
        raise ValueError('Use an absolute test parent outside the source tree')
    options.parent.mkdir(parents=True,exist_ok=True)
    temporary=protected_directory(options.parent/'private-temp')
    env=dict(os.environ,TEMP=str(temporary),TMP=str(temporary),PYTHONIOENCODING='utf-8',
             GPU_RUN_DOCKER_TESTS='1' if options.docker else '0')
    if options.legacy:
        run=create_run_directory(options.parent); env['GPU_HTTP_E2E_RUN_DIR']=str(run)
        config='config.http_e2e_settings'
    else:
        run=create_jupyter_run(options.parent)
        secrets=protected_directory(run/'secrets')
        for name in ('django.key','web.key','agent.key','watchdog.key'): load_or_create_key(secrets/name)
        env.update(GPU_JUPYTER_RUN_DIR=str(run),GPU_JUPYTER_SECRETS_DIR=str(secrets),DJANGO_DEBUG='0')
        config='config.jupyter_test_settings'
    path=run/'tests.log'
    with path.open('w',encoding='utf-8') as log:
        result=subprocess.run([sys.executable,str(PROJECT/'manage.py'),'test',*options.labels,
            '--noinput','-v','1','--settings='+config],cwd=PROJECT,env=env,stdout=log,stderr=subprocess.STDOUT)
    print('Retained test evidence: '+str(path))
    print('\n'.join(path.read_text(encoding='utf-8',errors='replace').splitlines()[-18:]))
    return result.returncode


if __name__=='__main__': raise SystemExit(main())
