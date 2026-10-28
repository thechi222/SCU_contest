"""Negative trust-boundary test: premature Host unpause permits same-UID signal."""
import ast
from pathlib import Path
base=Path(__file__).resolve().parent/'base_matrix.executed.py'
tree=ast.parse(base.read_text(encoding='utf-8'))
# Reuse exact reviewed test machinery, without executing its 12-case main block.
exec(compile(ast.Module(body=[node for node in tree.body if not isinstance(node,ast.Try)],type_ignores=[]),str(base),'exec'),globals())
CASE='unexpected-unpause'
ATTACK=r'''import threading,json
def try_signal():
 import os,signal,time
 while True:
  for name in os.listdir('/proc'):
   if not name.isdigit() or int(name) in (1,os.getpid()):continue
   try:
    command=open('/proc/'+name+'/cmdline','rb').read(65536)
    if b'READER_MARKER=True' in command:
     os.kill(int(name),signal.SIGKILL)
     status=open('/proc/self/status').read()
     caps=next(line for line in status.splitlines() if line.startswith('CapEff:'))
     print(json.dumps({'event':'same_uid_sigkill','pid':int(name),'uid':os.getuid(),'cap_eff':caps}),flush=True)
     return
   except (FileNotFoundError,ProcessLookupError):pass
  time.sleep(.01)
threading.Thread(target=try_signal,daemon=True).start()
'''
runtime=None;reader=None;timer=None;errors=[]
RESULT['scope']='negative shared-PID trust boundary under deliberately premature Host unpause'
RESULT['cases']={CASE:{'status':'BLOCKED','expected':'no archive; reader cannot be trusted after premature unpause'}}
row=RESULT['cases'][CASE]
try:
    CLIENT=docker.from_env(timeout=12);RESULT['engine']=CLIENT.version()['Version']
    assert CLIENT.images.get(IMAGE).id==IMAGE
    RESULT['source_sha256']={str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in
        (Path(__file__),base,SOURCE/'gpu_hosts/workspace_store.py',SOURCE/'gpu_hosts/jupyter_executor.py',
         SOURCE/'gpu_hosts/jupyter_agent.py',SOURCE/'gpu_hosts/jupyter_watchdog.py',
         SOURCE/'docker/security/seccomp.json',SOURCE/'docker/jupyter-cpu/approved-profile.json')}
    runtime=create(CASE,'runtime',ATTACK+WORKER);time.sleep(.3)
    raw=fixed_exec(runtime,CASE,"print(open('/proc/1/stat').read())").decode()
    start=int(raw[raw.rfind(')')+2:].split()[19])
    program=HEADER.replace('EXPECTED_START=0','EXPECTED_START='+str(start))+'\nREADER_MARKER=True\n'+collector+TAIL
    (HERE/'unexpected-unpause.reader.py').write_text(program,encoding='utf-8')
    own(runtime,CASE,'runtime');runtime.pause();own(runtime,CASE,'runtime')
    assert runtime.attrs['State']['Paused'];row['paused_before']=runtime.attrs['State']
    reader=create(CASE,'reader',program,target=runtime)
    def premature_unpause():
        try:
            own(runtime,CASE,'runtime');runtime.unpause();own(runtime,CASE,'runtime')
            row['host_unpause']={'at':time.monotonic(),'paused_after':runtime.attrs['State']['Paused']}
        except Exception as error:errors.append(repr(error))
    timer=threading.Timer(.8,premature_unpause);timer.daemon=True;timer.start()
    row['exit_code'],stdout,stderr,host_stop=capture(reader,CASE,'none')
    timer.join(2);assert not timer.is_alive() and not errors
    (HERE/'unexpected-unpause.tar').write_bytes(stdout);(HERE/'unexpected-unpause.stderr').write_bytes(stderr)
    events=[json.loads(line) for line in stderr.splitlines() if line.startswith(b'{')]
    assert events and any(event['event']=='identity' and event['target_events']['frozen']=='1' for event in events)
    assert row['host_unpause']['paused_after'] is False and row['exit_code']==137 and not stdout
    log=runtime.logs(stdout=True,stderr=False);(HERE/'attacker.stdout').write_bytes(log)
    attacks=[json.loads(line) for line in log.splitlines() if line.startswith(b'{')]
    assert attacks and attacks[0]['event']=='same_uid_sigkill' and attacks[0]['uid']==65532
    assert int(attacks[0]['cap_eff'].split(':',1)[1].strip(),16)==0
    row.update(status='PASS_EXPECTED_BOUNDARY_FAILURE',reader_untrusted_after_unpause=True,
               tar_bytes=len(stdout),events=events,attacks=attacks)
    RESULT['status']='PASS_NEGATIVE_SCOPE_ONLY'
except Exception as error:
    RESULT.update(status='BLOCKED',reason=str(error)[:400],error_type=type(error).__name__)
finally:
    if timer:timer.cancel();timer.join(2)
    stopped_reader=True
    if reader is not None:stopped_reader=stop(reader,CASE,'reader')
    if runtime is not None and stopped_reader:stop(runtime,CASE,'runtime')
    RESULT['all_created_confirmed_stopped']=len(RESULT['stops'])==len(CREATED)
    if not RESULT['all_created_confirmed_stopped']:RESULT['status']='BLOCKED'
    if CLIENT is not None:CLIENT.close()
    persist();print(json.dumps({'status':RESULT['status'],'containers':len(CREATED),
        'confirmed_stopped':len(RESULT['stops']),'reason':RESULT.get('reason')}))
    sys.exit(0 if RESULT['status']=='PASS_NEGATIVE_SCOPE_ONLY' else 2)
