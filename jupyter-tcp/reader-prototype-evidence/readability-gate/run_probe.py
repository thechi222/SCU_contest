"""Approved isolated shared-PID readability gate. No production integration."""
import hashlib,json,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1];SOURCE=ROOT/'outputs/GPU_RENT_JUPYTER_TCP'
sys.path.insert(0,str(SOURCE));sys.dont_write_bytecode=True
import docker
from docker.types import LogConfig
from gpu_hosts.jupyter_profile import seccomp_text
from gpu_hosts.jupyter_executor import WORKSPACE_OPTIONS
IMAGE='sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd'
RUN=HERE.name;LABELS={'reader-prototype.run':RUN,'reader-prototype.scope':'approved-shared-pid-network-none'}
RESULT={'status':'BLOCKED','scope':'readability-and-kernel-freeze-gate','run':RUN,
        'containers':[],'commands':[],'stops':[],'not_run':['archive/ZIP','timer adversarial cases',
        'archive rejection cases','reader fault injection','formal integration'],'production_changed':False}
CREATED=[];CLIENT=None
WORKER="""import os,struct,time
open('/workspace/sentinel.bin','wb').write(bytes(range(256))*16+b'fixed-tmpfs-sentinel')
with open('/workspace/counter','w+b',buffering=0) as stream:
 n=0
 while True:
  n+=1;stream.seek(0);stream.write(struct.pack('>Q',n));time.sleep(.005)
"""
READER=r'''import hashlib,json,os,time
def read(path,limit=16384):
 with open(path,'rb') as stream: return stream.read(limit)
def attempt(operation):
 try: return {'ok':True,'value':operation()}
 except OSError as error: return {'ok':False,'type':type(error).__name__,'errno':error.errno,'message':str(error)}
def events(path):
 return dict(line.split() for line in read(path).decode().splitlines())
result={'uid':os.getuid(),'gid':os.getgid(),'pid':os.getpid(),'probes':{}}
for prefix,pid in (('target',1),('reader',os.getpid())):
 for kind in ('pid','mnt','cgroup','user'):
  result['probes'][prefix+'_'+kind+'_ns']=attempt(lambda p=pid,k=kind:os.readlink('/proc/%s/ns/%s'%(p,k)))
 for kind in ('status','stat','cgroup','cmdline'):
  result['probes'][prefix+'_'+kind]=attempt(lambda p=pid,k=kind:read('/proc/%s/%s'%(p,k)).decode(errors='replace'))
result['probes']['target_root_link']=attempt(lambda:os.readlink('/proc/1/root'))
result['probes']['target_exe']=attempt(lambda:os.readlink('/proc/1/exe'))
result['probes']['target_frozen']=attempt(lambda:events('/proc/1/root/sys/fs/cgroup/cgroup.events'))
result['probes']['reader_frozen']=attempt(lambda:events('/sys/fs/cgroup/cgroup.events'))
result['probes']['target_workspace_stat']=attempt(lambda:list(os.stat('/proc/1/root/workspace')))
result['probes']['sentinel']=attempt(lambda:hashlib.sha256(read('/proc/1/root/workspace/sentinel.bin',4117)).hexdigest())
result['probes']['counter_before']=attempt(lambda:read('/proc/1/root/workspace/counter',9).hex())
time.sleep(1.35)
result['probes']['counter_after']=attempt(lambda:read('/proc/1/root/workspace/counter',9).hex())
print(json.dumps(result),flush=True)
'''
PREFLIGHT=r'''import hashlib,json,os
print(json.dumps({'sentinel_sha256':hashlib.sha256(open('/workspace/sentinel.bin','rb').read(4117)).hexdigest(),
 'pid1_stat':open('/proc/1/stat').read(),'pid_ns':os.readlink('/proc/1/ns/pid'),
 'init_exe':os.readlink('/proc/1/exe'),'init_cmdline':open('/proc/1/cmdline','rb').read(4096).decode(),
 'init_status':open('/proc/1/status').read(),'cgroup':open('/proc/1/cgroup').read()}))
'''

def persist():
    (HERE/'evidence.json').write_text(json.dumps(RESULT,indent=2),encoding='utf-8')

def own(container,role):
    container.reload()
    if (len(container.id)!=64 or container.id not in [item.id for item in CREATED]
            or container.name!=RUN+'-'+role
            or any(container.attrs['Config']['Labels'].get(k)!=v for k,v in LABELS.items())):
        raise RuntimeError('Refusing action on unknown container')

def info(container,role):
    own(container,role);value=container.attrs
    return {key:value[key] for key in ('Id','Name','Image','Config','HostConfig','Mounts','State','NetworkSettings')}

def create(role,program,target=None):
    kwargs=dict(image=IMAGE,name=RUN+'-'+role,labels=LABELS,entrypoint=['python','-I','-c',program],command=[],
        user='65532:65532',network_mode='none',read_only=True,privileged=False,cap_drop=['ALL'],
        security_opt=['no-new-privileges=true','seccomp='+seccomp_text()],runtime='runc',init=True,
        mem_limit=268435456 if target else 1073741824,memswap_limit=268435456 if target else 1073741824,
        nano_cpus=250000000 if target else 1000000000,pids_limit=32 if target else 128,
        auto_remove=False,restart_policy={'Name':'no'},healthcheck={'test':['NONE']},
        log_config=LogConfig(type='json-file',config={'max-size':'1m','max-file':'2'}))
    if target: kwargs['pid_mode']='container:'+target.id
    else: kwargs.update(tmpfs={'/workspace':WORKSPACE_OPTIONS},working_dir='/workspace')
    RESULT['commands'].append({'operation':'create','role':role,'kwargs':kwargs});persist()
    container=CLIENT.containers.create(**kwargs);CREATED.append(container)
    RESULT['containers'].append(info(container,role));persist()
    host=container.attrs['HostConfig']
    assert container.attrs['Image']==IMAGE and container.attrs['Config']['User']=='65532:65532'
    assert host['NetworkMode']=='none' and not host['PortBindings'] and not host['Binds']
    assert host['ReadonlyRootfs'] and not host['Privileged'] and host['CapDrop']==['ALL']
    assert not host.get('CapAdd') and host['Memory']==host['MemorySwap']==kwargs['mem_limit']
    assert host['PidsLimit']==kwargs['pids_limit'] and host['NanoCpus']==kwargs['nano_cpus']
    assert host['Init'] and host['Runtime']=='runc' and not host.get('VolumesFrom')
    assert not container.attrs['Mounts'] and host['RestartPolicy']['Name']=='no'
    assert host['PidMode']==('container:'+target.id if target else '')
    assert host['SecurityOpt']==kwargs['security_opt']
    container.start();return container

def stop(container,role):
    for attempt in range(2):
        try:
            own(container,role)
            if container.attrs['State'].get('Paused'): container.unpause()
            if container.attrs['State'].get('Running'): container.stop(timeout=2)
            own(container,role);state=container.attrs['State']
            assert state['Running'] is False and not any(state.get(k) for k in ('Paused','Restarting','Pid'))
            assert state['Status'] in ('created','exited','dead')
            RESULT['stops'].append({'id':container.id,'role':role,'state':state,'confirmed':True});persist()
            return True
        except Exception as error:
            RESULT.setdefault('stop_errors',[]).append({'id':container.id,'role':role,'attempt':attempt+1,'type':type(error).__name__})
    RESULT.update(status='BLOCKED',reason='Stop unconfirmed; retain exact IDs for recovery');persist();return False

try:
    CLIENT=docker.from_env(timeout=12)
    RESULT['engine']=CLIENT.version()['Version']
    assert CLIENT.images.get(IMAGE).id==IMAGE
    RESULT['source_sha256']={name:hashlib.sha256((SOURCE/name).read_bytes()).hexdigest() for name in
       ('gpu_hosts/jupyter_agent.py','gpu_hosts/jupyter_watchdog.py','gpu_hosts/workspace_store.py',
        'gpu_hosts/jupyter_executor.py','docker/security/seccomp.json','docker/jupyter-cpu/approved-profile.json')}
    runtime=create('runtime',WORKER);time.sleep(.3)
    own(runtime,'runtime')
    RESULT['commands'].append({'operation':'exec','role':'runtime','argv':['python','-I','-c',PREFLIGHT]})
    pre=runtime.exec_run(['python','-I','-c',PREFLIGHT],user='65532:65532')
    assert pre.exit_code==0;RESULT['preflight']=json.loads(pre.output);persist()
    runtime.pause();own(runtime,'runtime')
    assert runtime.attrs['State']['Paused'] and runtime.attrs['State']['Running']
    RESULT['paused_before']=runtime.attrs['State'];persist()
    reader=create('reader',READER,target=runtime)
    exit_status=reader.wait(timeout=12)['StatusCode']
    stdout=reader.logs(stdout=True,stderr=False);stderr=reader.logs(stdout=False,stderr=True)
    (HERE/'reader.stdout').write_bytes(stdout);(HERE/'reader.stderr').write_bytes(stderr)
    assert len(stdout)<=65536 and len(stderr)<=65536 and exit_status==0
    proof=json.loads(stdout);RESULT['reader_proof']=proof
    own(runtime,'runtime');RESULT['paused_after']=runtime.attrs['State'];assert runtime.attrs['State']['Paused']
    probes=proof['probes']
    required=('target_root_link','target_frozen','reader_frozen','target_workspace_stat','sentinel',
              'counter_before','counter_after','reader_pid_ns','target_pid_ns','reader_mnt_ns','target_mnt_ns',
              'reader_cgroup_ns','target_cgroup_ns')
    unavailable=[key for key in required if not probes[key]['ok']]
    if unavailable:
        RESULT.update(status='BLOCKED',reason='Required proc/root/frozen access was denied',unavailable=unavailable)
    else:
        assert probes['target_frozen']['value']['frozen']=='1' and probes['reader_frozen']['value']['frozen']=='0'
        assert probes['target_pid_ns']['value']==probes['reader_pid_ns']['value']
        assert probes['target_mnt_ns']['value']!=probes['reader_mnt_ns']['value']
        assert probes['target_cgroup_ns']['value']!=probes['reader_cgroup_ns']['value']
        assert probes['sentinel']['value']==RESULT['preflight']['sentinel_sha256']
        assert probes['counter_before']['value']==probes['counter_after']['value']
        RESULT.update(status='PASS_READABILITY_ONLY',reason='No archive/security qualification claimed')
except Exception as error:
    RESULT.update(status='BLOCKED',reason=str(error)[:400],error_type=type(error).__name__)
finally:
    reader_stopped=True
    for item in reversed(CREATED):
        role='reader' if item.name.endswith('-reader') else 'runtime'
        if role=='runtime' and not reader_stopped:
            RESULT.setdefault('unconfirmed',[]).append(item.id);continue
        confirmed=stop(item,role)
        if role=='reader': reader_stopped=confirmed
    RESULT['all_created_confirmed_stopped']=(len(RESULT['stops'])==len(CREATED) and all(row['confirmed'] for row in RESULT['stops']))
    if not RESULT['all_created_confirmed_stopped']: RESULT['status']='BLOCKED'
    if CLIENT is not None: CLIENT.close()
    persist()
    print(json.dumps({key:RESULT.get(key) for key in ('status','reason','unavailable','all_created_confirmed_stopped')}))
    sys.exit(0 if RESULT['status']=='PASS_READABILITY_ONLY' else 2)
