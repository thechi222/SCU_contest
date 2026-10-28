"""Host-only opt-in deployment. New labeled resources only; never remove anything."""
import argparse
import io
import ipaddress
import json
from pathlib import Path
import re
import ssl
import sys
import tarfile
import time
import uuid
from urllib.parse import urlsplit
PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from gpu_hosts.jupyter_profile import validate_engine,load_profile,PROFILE_PATH,seccomp_text
from gpu_hosts.workspace_store import write_private,_not_link
from tools.jupyter_support import load_jupyter_run,MARKER
from tools.jupyter_ingress import context_digest,load_web_image,probe_https,require_snapshot_qualification


def preflight(client,*,profile_path=PROFILE_PATH):
    if client.api.base_url not in {'http+docker://localnpipe','http+docker://localhost'}:
        raise ValueError('Only the local Docker Engine can be used')
    validate_engine(client.info())
    return load_profile(profile_path)


def load_prepared(directory):
    identity=load_jupyter_run(directory); directory=identity['directory']
    path=directory/'deployment.json'; _not_link(path)
    if path.stat().st_size>4096: raise ValueError('Invalid deployment manifest')
    data=json.loads(path.read_text())
    port=data.get('port'); ns=identity['namespace']
    if (data.get('format')!='gpu-rent-jupyter-deployment-v2' or data.get('directory')!=str(directory)
            or data.get('namespace')!=ns or type(port) is not int or not 1024<=port<=65535
            or data.get('origin')!=f'https://127.0.0.1:{port}'
            or any(data.get(key)!=ns+suffix for key,suffix in
                   [('db_volume','-state'),('secret_volume','-secrets'),('front_network','-front'),('backend_network','-backend')])):
        raise ValueError('Prepared deployment identity or publication was changed')
    return data


def claim_deployment(directory):
    data=load_prepared(directory)
    path=Path(directory)/'.deployment-attempted'
    if path.exists(): raise ValueError('This deployment was already attempted; retain and inspect it')
    write_private(path,b'1')
    return data


def web_arguments(data,image_id):
    # Revalidate to prevent caller-supplied volume paths or wildcard binding.
    if load_prepared(data['directory'])!=data or not re.fullmatch(r'sha256:[a-f0-9]{64}',image_id):
        raise ValueError('Invalid reviewed Web image or deployment')
    from docker.types import LogConfig
    return {'image':image_id,'name':data['namespace']+'-web',
        'labels':{'gpu-rent.managed':'true','gpu-rent.namespace':data['namespace'],'gpu-rent.role':'web'},
        'user':'10001:10001','read_only':True,'privileged':False,'cap_drop':['ALL'],
        'security_opt':['no-new-privileges=true','seccomp='+seccomp_text()],
        'nano_cpus':2000000000,'mem_limit':1073741824,'memswap_limit':1073741824,'pids_limit':128,
        'network':data['backend_network'],'dns':['127.0.0.1'],'sysctls':{'net.ipv4.ip_forward':'0'},
        'volumes':{data['db_volume']:{'bind':'/state','mode':'rw'},
                   data['secret_volume']:{'bind':'/secrets','mode':'ro'}},
        'environment':{'GPU_JUPYTER_RUN_DIR':'/state/'+Path(data['directory']).name,
            'GPU_JUPYTER_SECRETS_DIR':'/secrets','JUPYTER_PLATFORM_ORIGIN':data['origin']},
        'tmpfs':{'/tmp':'rw,noexec,nosuid,nodev,size=100663296,nr_inodes=4096,mode=1777'},
        'init':True,'runtime':'runc','auto_remove':False,'restart_policy':{'Name':'no'},
        'log_config':LogConfig(type='json-file',config={'max-size':'1m','max-file':'2'})}


def ingress_arguments(data,image_id,upstream):
    if load_prepared(data['directory'])!=data or not re.fullmatch(r'sha256:[a-f0-9]{64}',image_id):
        raise ValueError('Invalid fixed ingress image or deployment')
    address=ipaddress.ip_address(upstream)
    if address.version!=4 or not any(address in ipaddress.ip_network(net)
            for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('Ingress needs the registered private Web endpoint')
    from docker.types import LogConfig
    return {'image':image_id,'name':data['namespace']+'-ingress',
        'labels':{'gpu-rent.managed':'true','gpu-rent.namespace':data['namespace'],'gpu-rent.role':'ingress'},
        'entrypoint':['python','-I','/app/docker/web/ingress.py'],'command':[],
        'user':'10001:10001','read_only':True,'privileged':False,'cap_drop':['ALL'],
        'security_opt':['no-new-privileges=true','seccomp='+seccomp_text()],
        'nano_cpus':250000000,'mem_limit':134217728,'memswap_limit':134217728,'pids_limit':32,
        'network':data['front_network'],'dns':['127.0.0.1'],'sysctls':{'net.ipv4.ip_forward':'0'},
        'ports':{'8443/tcp':('127.0.0.1',data['port'])},
        'environment':{'GPU_INGRESS_UPSTREAM':str(address)},
        'init':True,'runtime':'runc','auto_remove':False,'restart_policy':{'Name':'no'},
        'log_config':LogConfig(type='json-file',config={'max-size':'1m','max-file':'2'})}


def _archive(files):
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w') as archive:
        for name,raw,directory in files:
            member=tarfile.TarInfo(name); member.uid=member.gid=10001
            member.mode=0o700 if directory else 0o600
            if directory: member.type=tarfile.DIRTYPE
            member.size=0 if directory else len(raw)
            archive.addfile(member,None if directory else io.BytesIO(raw))
    return buffer.getvalue()


def build_web(client,directory):
    preflight(client)
    data=load_prepared(directory)
    from docker.errors import ImageNotFound
    tag='gpu-rent/web:'+data['namespace']
    try: client.images.get(tag)
    except ImageNotFound: pass
    else: raise ValueError('Web tag already exists; do not overwrite it')
    before=context_digest(Path(directory)/'web-context')
    image,_=client.images.build(path=str(Path(directory)/'web-context'),
        dockerfile='docker/web/Dockerfile',tag=tag,rm=False,forcerm=False)
    if context_digest(Path(directory)/'web-context')!=before:
        raise ValueError('Web build context changed while the Image was built; retain it unapproved')
    write_private(Path(directory)/'web-image.json',json.dumps({'image_id':image.id,'tag':tag,
        'context_sha256':before}).encode())
    return image.id


def start_web(client,directory):
    preflight(client)
    data=load_prepared(directory); root=Path(directory)
    image_id=load_web_image(root)['image_id']
    arguments=web_arguments(data,image_id)
    if client.images.get(image_id).id!=image_id: raise ValueError('Web immutable image differs')
    ns=data['namespace']
    if (client.containers.list(all=True,filters={'label':'gpu-rent.namespace='+ns})
            or client.networks.list(names=[data['front_network'],data['backend_network']])
            or any(client.volumes.list(filters={'name':data[key]}) for key in ('db_volume','secret_volume'))):
        raise ValueError('Prepared namespace already has resources; inspect rather than recreate')
    claim_deployment(directory)
    labels={'gpu-rent.managed':'true','gpu-rent.namespace':ns}
    ids={}
    try:
        for key in ('db_volume','secret_volume'):
            ids[key]=client.volumes.create(name=data[key],labels=labels|{'gpu-rent.role':key}).name
        # User approved TCP-only ingress on NAT; Django Web stays isolated.
        for role,internal,mode in [('front',False,'nat'),('backend',True,'isolated')]:
            network=client.networks.create(data[role+'_network'],driver='bridge',internal=internal,
                enable_ipv6=False,options={'com.docker.network.bridge.gateway_mode_ipv4':mode},
                labels=labels|{'gpu-rent.role':role})
            ids[role+'_network']=network.id
        initializer=client.containers.create(image_id,name=ns+'-init',
            entrypoint=['python','-I','-c','raise SystemExit(0)'],command=[],user='10001:10001',
            network_mode='none',read_only=False,privileged=False,cap_drop=['ALL'],
            security_opt=['no-new-privileges=true','seccomp='+seccomp_text()],
            labels=labels|{'gpu-rent.role':'initializer'},auto_remove=False,
            volumes={data[k]:{'bind':destination,'mode':'rw'} for k,destination in
                     [('db_volume','/state'),('secret_volume','/secrets')]})
        ids['initializer']=initializer.id  # It is never started; fixed archive only.
        run_name=root.name
        if initializer.put_archive('/state',_archive([(run_name,b'',True),
                (run_name+'/'+MARKER,(root/MARKER).read_bytes(),False)])) is not True:
            raise ValueError('New state-volume initialization was not confirmed')
        files=[]
        for path in sorted((root/'secrets').rglob('*')):
            _not_link(path)
            relative=path.relative_to(root/'secrets').as_posix()
            if path.name.startswith('.'): continue
            files.append((relative,path.read_bytes() if path.is_file() else b'',path.is_dir()))
        if initializer.put_archive('/secrets',_archive(files)) is not True:
            raise ValueError('New secret-volume initialization was not confirmed')
        web=client.containers.create(**arguments); ids['web_container_id']=web.id
        web.start()
        web.reload()
        upstream=web.attrs['NetworkSettings']['Networks'][data['backend_network']]['IPAddress']
        ingress=client.containers.create(**ingress_arguments(data,image_id,upstream))
        ids['ingress_container_id']=ingress.id
        client.networks.get(ids['backend_network']).connect(ingress)
        write_private(root/'resources.json',json.dumps(ids|{'web_image_id':image_id},indent=2).encode())
        ingress.start()
        verify_ingress(client,directory)
        return ids
    except Exception:
        # No resource cleanup, data deletion or guessing that a partially started Web stopped.
        path=root/'partial-resources.json'
        if not path.exists(): write_private(path,json.dumps(ids,indent=2).encode())
        raise


def registered_executor(client,directory):
    """One identity loader for policy activation, Agent and real E2E."""
    data=load_prepared(directory); root=Path(directory)
    image=load_web_image(root)
    _not_link(root/'resources.json')
    if (root/'resources.json').stat().st_size>8192: raise ValueError('Oversized resource registration')
    resources=json.loads((root/'resources.json').read_text())
    if resources.get('web_image_id')!=image['image_id']:
        raise ValueError('Registered Image differs from the reviewed build')
    from gpu_hosts.jupyter_executor import JupyterDockerExecutor
    return JupyterDockerExecutor(client=client,namespace=data['namespace'],
        web_container_id=resources['web_container_id'],web_image_id=resources['web_image_id'],
        ingress_container_id=resources['ingress_container_id'],
        public_port=data['port'],front_network_id=resources['front_network'],
        backend_network_id=resources['backend_network'],
        db_volume=data['db_volume'],secret_volume=data['secret_volume'])


def verify_ingress(client,directory,*,timeout=30):
    preflight(client)
    data=load_prepared(directory)
    executor=registered_executor(client,directory)
    deadline=time.monotonic()+timeout
    while True:
        try:
            probe_https(data['origin'],Path(directory)/'host-ca/ca.crt',
                        timeout=max(0.1,min(3,deadline-time.monotonic())))
            break
        except ssl.SSLEOFError:
            pass  # Relay may accept TCP before Web finishes starting TLS.
        except ssl.SSLError:
            raise  # Certificate/hostname/protocol errors are never retried.
        except OSError:
            pass
        if time.monotonic()>=deadline: raise ValueError('Ingress HTTPS startup deadline exceeded')
        time.sleep(min(0.2,max(0,deadline-time.monotonic())))
    report={'status':'PASS','scope':'structure-and-strict-HTTPS-only','namespace':data['namespace'],
            'origin':data['origin'],'web_container_id':executor.web.id,
            'ingress_container_id':executor.ingress.id,'verified_at':time.time()}
    write_private(Path(directory)/('ingress-verification-'+uuid.uuid4().hex+'.json'),
                  json.dumps(report,indent=2).encode())
    return report


def enable_policy(client,directory):
    require_snapshot_qualification(directory)
    verify_ingress(client,directory)
    data=load_prepared(directory)
    executor=registered_executor(client,directory)
    result=executor.web.exec_run(['python','/app/manage.py','enable_jupyter_policy',
        '--settings=config.jupyter_settings'],user='10001:10001')
    if result.exit_code!=0: raise ValueError('Web rejected policy activation; verify watchdog/profile')
    return {'policy':'enabled','namespace':data['namespace']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=['preflight','build-web','start-web','verify-ingress','enable-policy'])
    parser.add_argument('--run-dir',type=Path)
    options=parser.parse_args()
    import docker
    client=None
    try:
        client=docker.from_env(timeout=10)
        if options.operation=='preflight':
            profile=preflight(client); print(json.dumps({'passed':True,'image_id':profile['image_id']}))
        elif options.run_dir is None: raise ValueError('--run-dir is required')
        elif options.operation=='build-web': print(json.dumps({'web_image_id':build_web(client,options.run_dir)}))
        elif options.operation=='start-web': print(json.dumps(start_web(client,options.run_dir)))
        elif options.operation=='verify-ingress': print(json.dumps(verify_ingress(client,options.run_dir)))
        else: print(json.dumps(enable_policy(client,options.run_dir)))
    except Exception as exc:
        blocked=str(exc).startswith('BLOCKED:') or options.operation=='preflight'
        print(json.dumps({'passed':False,'status':'BLOCKED' if blocked else 'FAIL',
                          'error_type':type(exc).__name__,'reason':str(exc)[:300]})); return 2 if blocked else 1
    finally:
        if client is not None: client.close()
    return 0


if __name__=='__main__': raise SystemExit(main())
