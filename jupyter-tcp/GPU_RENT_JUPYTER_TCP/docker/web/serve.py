"""Migrate only the marked installation, seed disabled policy, then serve TLS."""
import importlib.util
import os
from pathlib import Path
import sys
sys.path.insert(0,'/app')


def main():
    spec=importlib.util.find_spec('docker')
    # /app/docker contains reviewed build/security assets, not SDK Python code.
    assets_namespace=(spec is not None and spec.origin is None
        and list(spec.submodule_search_locations or ())==['/app/docker'])
    if (spec is not None and not assets_namespace or Path('/var/run/docker.sock').exists()
            or os.environ.get('DOCKER_HOST') or Path('/proc/sys/net/ipv4/ip_forward').read_text().strip()!='0'):
        raise RuntimeError('Web isolation checks failed')
    import django
    django.setup()
    from django.core.management import call_command
    call_command('migrate',interactive=False,verbosity=0)
    call_command('seed_jupyter',verbosity=0)
    import uvicorn
    uvicorn.run('config.jupyter_asgi:application',host='0.0.0.0',port=8443,
        ssl_certfile='/secrets/tls/server.crt',ssl_keyfile='/secrets/tls/server.key',
        ws='websockets-sansio',http='h11',access_log=False,log_level='warning',workers=1,
        ws_max_size=8*1024*1024,ws_max_queue=4,limit_concurrency=32,
        timeout_keep_alive=5,proxy_headers=False,server_header=False)


if __name__=='__main__': main()
