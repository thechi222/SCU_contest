"""Synthetic shared-PID reader matrix, authorized 2026-10-28. No integration."""
import ast,hashlib,io,json,struct,sys,threading,time,zipfile
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
SOURCE=ROOT/'outputs/GPU_RENT_JUPYTER_TCP';OLD=ROOT/'work/snapshot-prototype'
sys.path.insert(0,str(SOURCE));sys.dont_write_bytecode=True
import docker
from docker.types import LogConfig
from gpu_hosts.jupyter_profile import seccomp_text
from gpu_hosts.jupyter_executor import WORKSPACE_OPTIONS
from gpu_hosts.workspace_store import validated_files,export_zip
IMAGE='sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd'
RUN=HERE.name;CREATED=[];CLIENT=None
RESULT={'status':'BLOCKED','run':RUN,'scope':'synthetic shared-PID/cgroup-frozen reader prototype',
        'containers':[],'cases':{},'commands':[],'stops':[],'production_changed':False,
        'not_run':['formal collector integration / platform E2E','80MiB archive/Host streaming transport qualification',
          'Host crash or Docker Engine loss','unexpected transient Host unpause/refreeze',
          'fork/thread/PID reuse/D-state/OOM stress','all Unicode/depth/path limits/device/socket cases',
          'full malicious shared-PID memory/fd/ptrace attack analysis']}
old_program=(OLD/'run_prototype.py').read_text(encoding='utf-8')
constants={node.targets[0].id:ast.literal_eval(node.value) for node in ast.parse(old_program).body
    if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)
       and node.targets[0].id in ('WORKER','TIMER_SETUP')}
WORKER=constants['WORKER'];TIMER=constants['TIMER_SETUP']
RESTOP=TIMER+'''import os,time,struct,signal
open('/workspace/sentinel.bin','wb').write(bytes(range(256))*16+b'fixed-tmpfs-sentinel')
stream=open('/workspace/counter','w+b',buffering=0);stream.write(struct.pack('>Q',0));n=0
def resumed(signum,frame):
 global n
 n+=1;stream.seek(0);stream.write(struct.pack('>Q',n));os.kill(os.getpid(),signal.SIGSTOP)
signal.signal(signal.SIGCONT,resumed)
while True:time.sleep(.05)
'''
old_helper=(OLD/'fixed_helper.py').read_text(encoding='utf-8')
collector=old_helper[old_helper.index('class BoundedBuffer'):old_helper.index('\ndef cancel(')]
collector=collector.replace('os.open("/workspace",','os.open("/proc/1/root/workspace",')
HEADER=r'''import hashlib,io,json,os,signal,stat,sys,tarfile,time
MAX_DATA=64*1024*1024
MAX_ENTRIES=8192
MAX_ARCHIVE=80*1024*1024-33
DEADLINE=time.monotonic()+8
EXPECTED_START=0
FAULT='none'
def emit(event,**data):print(json.dumps(dict(event=event,**data)),file=sys.stderr,flush=True)
def read(path,limit=16384):
 with open(path,'rb') as stream:return stream.read(limit)
def events(path):return dict(line.split() for line in read(path).decode().splitlines())
def frozen():
 assert events('/proc/1/root/sys/fs/cgroup/cgroup.events')['frozen']=='1','runtime not cgroup frozen'
 assert events('/sys/fs/cgroup/cgroup.events')['frozen']=='0','reader unexpectedly frozen'
def check_time():
 if time.monotonic()>DEADLINE:raise TimeoutError('reader deadline')
 frozen()
def counter():
 value=read('/proc/1/root/workspace/counter',9)
 assert len(value)==8
 return value.hex()
def identity():
 status=dict(line.split(':',1) for line in read('/proc/self/status').decode().splitlines() if ':' in line)
 assert os.getuid()==os.getgid()==65532
 assert all(int(status[key].strip(),16)==0 for key in ('CapEff','CapPrm','CapBnd','CapAmb'))
 assert status['Seccomp'].strip()=='2' and status['NoNewPrivs'].strip()=='1'
 raw=read('/proc/1/stat').decode();start=int(raw[raw.rfind(')')+2:].split()[19])
 assert start==EXPECTED_START,'PID1 lifetime changed'
 assert os.readlink('/proc/1/exe')=='/usr/sbin/docker-init'
 assert read('/proc/1/cmdline',4096).startswith(b'/sbin/docker-init\x00--\x00')
 ns={role:{kind:os.readlink('/proc/%s/ns/%s'%(pid,kind)) for kind in ('pid','mnt','cgroup','user')}
     for role,pid in (('target',1),('reader',os.getpid()))}
 assert ns['target']['pid']==ns['reader']['pid']
 assert ns['target']['mnt']!=ns['reader']['mnt'] and ns['target']['cgroup']!=ns['reader']['cgroup']
 frozen();workspace=os.stat('/proc/1/root/workspace');quota=os.statvfs('/proc/1/root/workspace')
 assert workspace.st_uid==65532 and stat.S_IMODE(workspace.st_mode)==0o700
 assert quota.f_blocks*quota.f_frsize==67108864 and quota.f_files==8192
 emit('identity',namespaces=ns,pid1_start=start,uid=os.getuid(),pid=os.getpid(),
      target_events=events('/proc/1/root/sys/fs/cgroup/cgroup.events'),reader_events=events('/sys/fs/cgroup/cgroup.events'),
      status={key:status[key].strip() for key in ('CapEff','CapPrm','CapBnd','CapAmb','Seccomp','NoNewPrivs')},
      workspace_bytes=quota.f_blocks*quota.f_frsize,workspace_inodes=quota.f_files)
'''
TAIL=r'''
try:
 assert sys.stdin.buffer.read(1)==b'R','fixed Host release byte required'
 identity()
 before=counter();time.sleep(1.6);after=counter();frozen()
 emit('hold',seconds=1.6,before=before,after=after,equal=before==after,
      target_events=events('/proc/1/root/sys/fs/cgroup/cgroup.events'))
 assert before==after,'writer progressed during cgroup freeze'
 if FAULT=='raise':raise RuntimeError('fixed injected reader exception')
 if FAULT=='selfkill':os.kill(os.getpid(),signal.SIGKILL)
 if FAULT=='selfstop':os.kill(os.getpid(),signal.SIGSTOP)
 raw,manifest,counters=collect();identity();frozen()
 emit('archive',bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),manifest=manifest,
      inodes=counters[0],data_bytes=counters[1])
 sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()
except BaseException as error:
 emit('error',type=type(error).__name__,message=str(error));sys.exit(3)
'''

def persist():
    (HERE/'evidence.json').write_text(json.dumps(RESULT,indent=2),encoding='utf-8')

def own(container,case,role):
    container.reload();labels=container.attrs['Config']['Labels']
    assert len(container.id)==64 and any(row[0].id==container.id for row in CREATED)
    assert container.name==RUN+'-'+case+'-'+role
    assert labels.get('reader-prototype.run')==RUN and labels.get('reader-prototype.case')==case
    assert labels.get('reader-prototype.scope')=='approved-shared-pid-network-none'

def info(container,case,role):
    own(container,case,role)
    return dict(case=case,role=role,**{key:container.attrs[key] for key in
        ('Id','Name','Image','Config','HostConfig','Mounts','State','NetworkSettings')})

def create(case,role,program,target=None):
    labels={'reader-prototype.run':RUN,'reader-prototype.case':case,'reader-prototype.scope':'approved-shared-pid-network-none'}
    kwargs=dict(image=IMAGE,name=RUN+'-'+case+'-'+role,labels=labels,entrypoint=['python','-I','-c',program],command=[],
        user='65532:65532',network_mode='none',read_only=True,privileged=False,cap_drop=['ALL'],
        security_opt=['no-new-privileges=true','seccomp='+seccomp_text()],runtime='runc',init=True,
        mem_limit=268435456 if target else 1073741824,memswap_limit=268435456 if target else 1073741824,
        nano_cpus=250000000 if target else 1000000000,pids_limit=32 if target else 128,
        auto_remove=False,restart_policy={'Name':'no'},healthcheck={'test':['NONE']},
        log_config=LogConfig(type='json-file',config={'max-size':'1m','max-file':'2'}))
    if target:
        kwargs.update(pid_mode='container:'+target.id,stdin_open=True,
                      log_config=LogConfig(type='none'))
    else: kwargs.update(tmpfs={'/workspace':WORKSPACE_OPTIONS},working_dir='/workspace')
    RESULT['commands'].append({'operation':'create','case':case,'role':role,'kwargs':kwargs});persist()
    try: container=CLIENT.containers.create(**kwargs)
    except Exception:
        # Recover only this exact expected name/labels if the create reply was lost.
        try:
            recovered=CLIENT.containers.get(kwargs['name'])
            if recovered.attrs['Config']['Labels']==labels:
                CREATED.append((recovered,case,role))
        except Exception: RESULT.setdefault('ambiguous_create_names',[]).append(kwargs['name'])
        raise
    CREATED.append((container,case,role));RESULT['containers'].append(info(container,case,role));persist()
    host=container.attrs['HostConfig']
    assert container.attrs['Image']==IMAGE and container.attrs['Config']['User']=='65532:65532'
    assert host['NetworkMode']=='none' and not host['PortBindings'] and not host['Binds'] and not container.attrs['Mounts']
    assert host['ReadonlyRootfs'] and not host['Privileged'] and host['CapDrop']==['ALL'] and not host.get('CapAdd')
    assert host['Memory']==host['MemorySwap']==kwargs['mem_limit'] and host['PidsLimit']==kwargs['pids_limit']
    assert host['NanoCpus']==kwargs['nano_cpus'] and host['Init'] and host['Runtime']=='runc'
    assert host['SecurityOpt']==kwargs['security_opt'] and not host.get('VolumesFrom')
    assert host['PidMode']==('container:'+target.id if target else '')
    container.start();return container

def capture(reader,case,fault):
    # Binary archive bytes must not pass through Docker's UTF-8 json logs.
    from docker.utils.socket import read
    attached=CLIENT.api.attach_socket(reader.id,params={'stdin':True,'stdout':True,'stderr':True,
                                                        'stream':True,'logs':False})
    output={1:bytearray(),2:bytearray()};errors=[]
    def exact(count,allow_eof=False):
        value=bytearray()
        while len(value)<count:
            part=read(attached,min(65536,count-len(value)))
            if not part:
                if allow_eof and not value:return None
                raise ValueError('Truncated Docker attach frame')
            value.extend(part)
        return bytes(value)
    def consume():
        try:
            while True:
                header=exact(8,allow_eof=True)
                if header is None:break
                channel,size=struct.unpack('>BxxxI',header)
                if header[1:4]!=b'\0\0\0' or channel not in (1,2) or size>1024*1024:
                    raise ValueError('Invalid or oversized attach frame')
                limit=80*1024*1024 if channel==1 else 1024*1024
                if len(output[channel])+size>limit:raise ValueError('Bounded output exceeded')
                output[channel].extend(exact(size))
        except Exception as error:errors.append(type(error).__name__+': '+str(error)[:200])
    thread=threading.Thread(target=consume,daemon=True);thread.start()
    RESULT['commands'].append({'operation':'raw-attach-fixed-release','case':case,'container_id':reader.id,
                              'stdin_hex':'52','stdout_limit':80*1024*1024,'stderr_limit':1024*1024})
    try:
        attached.sendall(b'R')
        try:exit_code=reader.wait(timeout=5)['StatusCode'];host_stop=False
        except Exception as error:
            RESULT['cases'][case]['host_deadline_error']=type(error).__name__
            assert fault=='selfstop'
            assert stop(reader,case,'reader');exit_code=None;host_stop=True
        thread.join(2)
        if thread.is_alive():raise TimeoutError('Attach reader did not close after container stopped')
        if errors:raise RuntimeError(errors)
        return exit_code,bytes(output[1]),bytes(output[2]),host_stop
    finally:attached.close()

def stop(container,case,role):
    for attempt in range(2):
        try:
            own(container,case,role)
            if container.attrs['State'].get('Paused'):container.unpause()
            if container.attrs['State'].get('Running'):container.stop(timeout=2)
            own(container,case,role);state=container.attrs['State']
            assert state['Running'] is False and not any(state.get(k) for k in ('Paused','Restarting','Pid'))
            assert state['Status'] in ('created','exited','dead')
            RESULT['stops'].append({'id':container.id,'case':case,'role':role,'state':state});persist();return True
        except Exception as error:
            RESULT.setdefault('stop_errors',[]).append({'id':container.id,'attempt':attempt+1,'type':type(error).__name__})
    RESULT.setdefault('unconfirmed',[]).append(container.id);return False

def fixed_exec(container,case,program):
    own(container,case,'runtime');RESULT['commands'].append({'operation':'exec-before-pause','case':case,
        'container_id':container.id,'argv':['python','-I','-c',program]});persist()
    response=container.exec_run(['python','-I','-c',program],user='65532:65532')
    assert response.exit_code==0,response.output[:500]
    return response.output

def scenario(case,worker=WORKER,setup='',fault='none',reject=False,inode_limit=8192):
    row={'status':'BLOCKED','expected':'reject' if reject else 'bytes roundtrip','no_host_exec_during_hold':True}
    RESULT['cases'][case]=row;runtime=None;reader=None;stopped_reader=False
    try:
        runtime=create(case,'runtime',worker);time.sleep(.3)
        if setup:fixed_exec(runtime,case,setup)
        pre=json.loads(fixed_exec(runtime,case,"import os,json;print(json.dumps({'pid1_stat':open('/proc/1/stat').read(),'worker_timers':{p:open('/proc/'+p+'/timers').read() for p in os.listdir('/proc') if p.isdigit() and os.path.exists('/proc/'+p+'/timers')}}))"))
        row['preflight']=pre
        raw=pre['pid1_stat'];start=int(raw[raw.rfind(')')+2:].split()[19])
        program=(HEADER.replace('EXPECTED_START=0','EXPECTED_START='+str(start))
                 .replace("FAULT='none'",'FAULT='+repr(fault))
                 .replace('MAX_ENTRIES=8192','MAX_ENTRIES='+str(inode_limit)))+collector+TAIL
        (HERE/(case+'.reader.py')).write_text(program,encoding='utf-8')
        own(runtime,case,'runtime');runtime.pause();own(runtime,case,'runtime')
        assert runtime.attrs['State']['Paused'];row['paused_before']=runtime.attrs['State']
        reader=create(case,'reader',program,target=runtime)
        row['exit_code'],stdout,stderr,host_stop=capture(reader,case,fault)
        row['host_deadline_stop']=host_stop
        if host_stop:stopped_reader=True
        assert len(stdout)<=80*1024*1024 and len(stderr)<=1024*1024
        (HERE/(case+'.tar')).write_bytes(stdout);(HERE/(case+'.stderr')).write_bytes(stderr)
        row.update(tar_bytes=len(stdout),tar_sha256=hashlib.sha256(stdout).hexdigest(),
                   events=[json.loads(line) for line in stderr.splitlines() if line.startswith(b'{')])
        own(runtime,case,'runtime');row['paused_after']=runtime.attrs['State'];assert runtime.attrs['State']['Paused']
        holds=[event for event in row['events'] if event['event']=='hold']
        assert holds and holds[0]['equal']
        if reject:
            assert not stdout and (row.get('exit_code',1)!=0 or row.get('host_deadline_stop'))
            row['status']='PASS_EXPECTED_REJECTION_OR_STOP'
        else:
            assert row['exit_code']==0
            archive_event=[event for event in row['events'] if event['event']=='archive'][-1]
            assert archive_event['bytes']==len(stdout) and archive_event['sha256']==hashlib.sha256(stdout).hexdigest()
            files=dict(validated_files(stdout));saved=export_zip(stdout)
            (HERE/(case+'.zip')).write_bytes(saved)
            with zipfile.ZipFile(io.BytesIO(saved)) as zipped:
                assert {name:zipped.read(name) for name in zipped.namelist()}==files
            expected=bytes(range(256))*16+b'fixed-tmpfs-sentinel'
            assert files['sentinel.bin']==expected and files['counter'].hex()==holds[0]['before']
            row.update(status='PASS_SYNTHETIC_ROUNDTRIP',file_sha256={name:hashlib.sha256(value).hexdigest() for name,value in files.items()},
                       zip_sha256=hashlib.sha256(saved).hexdigest(),zip_bytes=len(saved))
        if not stopped_reader:stopped_reader=stop(reader,case,'reader')
        assert stopped_reader
        if not reject:
            own(runtime,case,'runtime');runtime.unpause();time.sleep(.35)
            after=fixed_exec(runtime,case,"print(open('/workspace/counter','rb').read(9).hex())").decode().strip()
            row['after_resume_counter']=after
            assert after!=holds[0]['after']
        print(json.dumps({'case':case,'status':row['status']}),flush=True)
    finally:
        if reader is not None and not stopped_reader:stopped_reader=stop(reader,case,'reader')
        if runtime is not None and (reader is None or stopped_reader):assert stop(runtime,case,'runtime')
        persist()

try:
    CLIENT=docker.from_env(timeout=12);RESULT['engine']=CLIENT.version()['Version']
    assert CLIENT.images.get(IMAGE).id==IMAGE
    RESULT['source_sha256']={str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in
        (OLD/'fixed_helper.py',OLD/'run_prototype.py',Path(__file__),SOURCE/'gpu_hosts/workspace_store.py',
         SOURCE/'gpu_hosts/jupyter_executor.py',SOURCE/'gpu_hosts/jupyter_agent.py',SOURCE/'gpu_hosts/jupyter_watchdog.py',
         SOURCE/'docker/security/seccomp.json',SOURCE/'docker/jupyter-cpu/approved-profile.json')}
    (HERE/'collector.executed.py').write_text(collector,encoding='utf-8')
    scenario('normal')
    scenario('timer-continuous',worker=TIMER+WORKER)
    scenario('timer-restop',worker=RESTOP)
    scenario('symlink',setup="import os;os.symlink('/etc/passwd','/workspace/bad')",reject=True)
    scenario('fifo',setup="import os;os.mkfifo('/workspace/bad')",reject=True)
    scenario('hardlink',setup="import os;os.link('/workspace/sentinel.bin','/workspace/bad')",reject=True)
    scenario('unsafe',setup="open('/workspace/bad:name','wb').close()",reject=True)
    scenario('sparse',setup="with open('/workspace/bad','wb') as stream:stream.truncate(67108865)",reject=True)
    scenario('inode-bound',reject=True,inode_limit=2)
    scenario('exception',fault='raise',reject=True)
    scenario('reader-kill',fault='selfkill',reject=True)
    scenario('reader-stop',fault='selfstop',reject=True)
    RESULT['status']='PASS_SCOPED_PROTOTYPE_ONLY'
except Exception as error:
    RESULT.update(status='BLOCKED',error_type=type(error).__name__,reason=str(error)[:500])
finally:
    # Recovery handles early create/start failures independently; reader first.
    for container,case,role in sorted(CREATED,key=lambda item:0 if item[2]=='reader' else 1):
        if any(row['id']==container.id for row in RESULT['stops']):continue
        if role=='runtime' and any(c==case and r=='reader' and not any(s['id']==x.id for s in RESULT['stops'])
                                  for x,c,r in CREATED):
            RESULT.setdefault('unconfirmed',[]).append(container.id);continue
        stop(container,case,role)
    RESULT['all_created_confirmed_stopped']=(len(RESULT['stops'])==len(CREATED))
    if not RESULT['all_created_confirmed_stopped']:RESULT['status']='BLOCKED'
    if CLIENT is not None:CLIENT.close()
    persist();print(json.dumps({'status':RESULT['status'],'containers':len(CREATED),
                                'confirmed_stopped':len(RESULT['stops']),'reason':RESULT.get('reason')}))
    sys.exit(0 if RESULT['status']=='PASS_SCOPED_PROTOTYPE_ONLY' else 2)
