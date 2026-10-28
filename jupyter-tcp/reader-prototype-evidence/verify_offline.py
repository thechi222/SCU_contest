"""Read synthetic evidence only. No Docker, DB, network, extract or writes."""
import argparse,hashlib,io,json,sys,zipfile
from pathlib import Path
sys.dont_write_bytecode=True
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source',type=Path,required=True)
args=parser.parse_args()
root=Path(__file__).resolve().parent
manifest=json.loads((root/'ARTIFACT_SHA256.json').read_text(encoding='utf-8'))
for name,digest in manifest.items():
    path=root/name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        raise ValueError('Artifact hash mismatch: '+name)
data=json.loads((root/'matrix-success/evidence.json').read_text(encoding='utf-8'))
sys.path.insert(0,str(args.source.resolve()))
from gpu_hosts.workspace_store import validated_files
for name in ('gpu_hosts/workspace_store.py','gpu_hosts/jupyter_executor.py','gpu_hosts/jupyter_agent.py',
             'gpu_hosts/jupyter_watchdog.py','docker/security/seccomp.json','docker/jupyter-cpu/approved-profile.json'):
    expected=next(digest for key,digest in data['source_sha256'].items() if key.replace('\\','/').endswith('/'+name))
    if hashlib.sha256((args.source/name).read_bytes()).hexdigest()!=expected:
        raise ValueError('Referenced source changed: '+name)
assert len(data['cases'])==12
for case,row in data['cases'].items():
    raw=(root/'matrix-success'/(case+'.tar')).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==row['tar_sha256'] and len(raw)==row['tar_bytes']
    events=[json.loads(line) for line in (root/'matrix-success'/(case+'.stderr')).read_bytes().splitlines() if line.startswith(b'{')]
    hold=next(value for value in events if value['event']=='hold')
    assert hold['equal'] and hold['before']==hold['after'] and hold['target_events']['frozen']=='1'
    identities=[value for value in events if value['event']=='identity']
    assert identities and all(value['target_events']['frozen']=='1' and value['reader_events']['frozen']=='0' for value in identities)
    if case in ('normal','timer-continuous','timer-restop'):
        files=dict(validated_files(raw))
        zipped_bytes=(root/'matrix-success'/(case+'.zip')).read_bytes()
        assert hashlib.sha256(zipped_bytes).hexdigest()==row['zip_sha256']
        with zipfile.ZipFile(io.BytesIO(zipped_bytes)) as zipped:
            assert {name:zipped.read(name) for name in zipped.namelist()}==files
        assert files['sentinel.bin']==bytes(range(256))*16+b'fixed-tmpfs-sentinel'
        assert files['counter'].hex()==hold['before'] and row['after_resume_counter']!=hold['after']
    else:
        assert not raw and row['status']=='PASS_EXPECTED_REJECTION_OR_STOP'
attack=json.loads((root/'premature-unpause-signal/evidence.json').read_text(encoding='utf-8'))
negative=attack['cases']['unexpected-unpause']
assert attack['status']=='PASS_NEGATIVE_SCOPE_ONLY' and negative['exit_code']==137
assert negative['host_unpause']['paused_after'] is False
assert (root/'premature-unpause-signal/unexpected-unpause.tar').read_bytes()==b''
assert negative['attacks'][0]['uid']==65532 and int(negative['attacks'][0]['cap_eff'].split(':',1)[1].strip(),16)==0
print(json.dumps({'status':'PASS_EVIDENCE_REREAD_ONLY','cases':13,'roundtrips':3,'expected_rejections_or_stops':9,
                  'premature_unpause_signal_boundary':True,
                  'docker_contacted':False,'formal_snapshot_qualified':False}))
