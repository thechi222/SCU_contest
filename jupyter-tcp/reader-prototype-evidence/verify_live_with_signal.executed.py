"""Independent re-read of synthetic evidence plus read-only current Docker inspect."""
import argparse,hashlib,io,json,re,sys,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];SOURCE=ROOT/'outputs/GPU_RENT_JUPYTER_TCP'
sys.path.insert(0,str(SOURCE));sys.dont_write_bytecode=True
from gpu_hosts.workspace_store import validated_files
from gpu_hosts.jupyter_executor import WORKSPACE_OPTIONS
from gpu_hosts.jupyter_profile import seccomp_text
import docker
WORK=ROOT/'work/ingress-implementation'
names=['snapshot-reader-prototype-'+value for value in
       ('0ba81470f5124ab49e69ba741f7b0bed','facbe686edd54045b4b6771944e9b88d',
        'a0e107cee71a470f9df154ef158e1d59','b20db1a76fe54127ad764008b9f4cbc5',
        '477afc6d39e84f3f813eafbb51d31ef2')]
result={'status':'FAIL','scope':'offline bytes re-read plus live exact-ID inspect','runs':[],
        'all_sources_unchanged':True,'formal_snapshot_qualified':False}
client=docker.from_env(timeout=12)
try:
    for name in names:
        folder=ROOT/'work'/name;data=json.loads((folder/'evidence.json').read_text(encoding='utf-8'))
        row={'run':name,'recorded_status':data['status'],'containers':[]}
        for identity in data.get('containers',[]):
            container=client.containers.get(identity['Id']);attrs=container.attrs;host=attrs['HostConfig']
            assert attrs['Image']=='sha256:c0d293a63f3aa87d9f5160e803b21b633509205c450087805b4b675f938f74cd'
            assert attrs['Config']['Labels']['reader-prototype.run']==name
            assert container.id==identity['Id'] and len(container.id)==64
            assert host['NetworkMode']=='none' and not host['Binds'] and not host['PortBindings'] and not attrs['Mounts']
            assert attrs['Config']['User']=='65532:65532' and host['CapDrop']==['ALL'] and not host.get('CapAdd')
            assert host['ReadonlyRootfs'] and not host['Privileged'] and host['Init'] and host['Runtime']=='runc'
            assert host['SecurityOpt']==['no-new-privileges=true','seccomp='+seccomp_text()]
            assert host['RestartPolicy']['Name']=='no' and not host['AutoRemove'] and not host.get('VolumesFrom')
            reader=container.name.endswith('-reader')
            assert host['NanoCpus']==(250000000 if reader else 1000000000)
            assert host['Memory']==host['MemorySwap']==(268435456 if reader else 1073741824)
            assert host['PidsLimit']==(32 if reader else 128)
            if reader:
                assert host['PidMode'].startswith('container:')
                target=client.containers.get(host['PidMode'][10:])
                assert target.id in [item['Id'] for item in data['containers']]
                assert not target.attrs['HostConfig']['PidMode']
                assert target.attrs['Config']['Labels']==attrs['Config']['Labels']
                if name in names[-2:]:assert host['LogConfig']['Type']=='none'
            else:assert host['Tmpfs']=={'/workspace':WORKSPACE_OPTIONS} and not host['PidMode']
            state=attrs['State']
            assert state['Running'] is False and not any(state.get(key) for key in ('Paused','Restarting','Pid'))
            assert state['Status'] in ('created','exited','dead')
            row['containers'].append({'id':container.id,'name':container.name,'stopped':True,'role':'reader' if reader else 'runtime'})
        for path,expected in data.get('source_sha256',{}).items():
            actual_path=Path(path) if Path(path).is_absolute() else SOURCE/path
            assert hashlib.sha256(actual_path.read_bytes()).hexdigest()==expected
        result['runs'].append(row)
    folder=ROOT/'work'/names[-2];data=json.loads((folder/'evidence.json').read_text(encoding='utf-8'))
    assert data['status']=='PASS_SCOPED_PROTOTYPE_ONLY' and len(data['cases'])==12
    result['cases']={}
    for case,row in data['cases'].items():
        raw=(folder/(case+'.tar')).read_bytes()
        assert len(raw)==row['tar_bytes'] and hashlib.sha256(raw).hexdigest()==row['tar_sha256']
        events=[json.loads(line) for line in (folder/(case+'.stderr')).read_bytes().splitlines() if line.startswith(b'{')]
        holds=[item for item in events if item['event']=='hold'];identities=[item for item in events if item['event']=='identity']
        assert holds and holds[0]['equal'] and holds[0]['before']==holds[0]['after']
        assert holds[0]['seconds']==1.6 and holds[0]['target_events']['frozen']=='1'
        assert identities and all(item['target_events']['frozen']=='1' and item['reader_events']['frozen']=='0' for item in identities)
        for item in identities:
            ns=item['namespaces'];assert ns['target']['pid']==ns['reader']['pid']
            assert ns['target']['mnt']!=ns['reader']['mnt'] and ns['target']['cgroup']!=ns['reader']['cgroup']
            assert item['uid']==65532 and item['status']['Seccomp']=='2' and item['status']['NoNewPrivs']=='1'
            assert all(int(item['status'][key],16)==0 for key in ('CapEff','CapPrm','CapBnd','CapAmb'))
        if case in ('normal','timer-continuous','timer-restop'):
            files=dict(validated_files(raw));zip_bytes=(folder/(case+'.zip')).read_bytes()
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zipped:
                assert {name:zipped.read(name) for name in zipped.namelist()}==files
            assert files['sentinel.bin']==bytes(range(256))*16+b'fixed-tmpfs-sentinel'
            assert files['counter'].hex()==holds[0]['before']
            assert row['after_resume_counter']!=holds[0]['after']
            archive=[item for item in events if item['event']=='archive'][-1]
            assert archive['sha256']==hashlib.sha256(raw).hexdigest() and archive['bytes']==len(raw)
            assert hashlib.sha256(zip_bytes).hexdigest()==row['zip_sha256']
            if case.startswith('timer-'):
                assert any(re.search(r'signal:\s+18',value) and 'ClockID: 1' in value for value in row['preflight']['worker_timers'].values())
        else:assert not raw and row['status']=='PASS_EXPECTED_REJECTION_OR_STOP'
        result['cases'][case]={'verified':True,'recorded_status':row['status'],'hold_counter':holds[0]['before'],
                              'tar_bytes':len(raw),'exit_code':row.get('exit_code'),'host_deadline_stop':row.get('host_deadline_stop')}
    result['retained_stopped_containers']=sum(len(row['containers']) for row in result['runs'])
    assert result['retained_stopped_containers']==30
    attack_root=ROOT/'work'/names[-1]
    attack=json.loads((attack_root/'evidence.json').read_text(encoding='utf-8'))
    attack_case=attack['cases']['unexpected-unpause']
    assert attack['status']=='PASS_NEGATIVE_SCOPE_ONLY' and attack_case['exit_code']==137
    assert attack_case['host_unpause']['paused_after'] is False
    assert (attack_root/'unexpected-unpause.tar').read_bytes()==b''
    assert attack_case['attacks'][0]['uid']==65532
    assert int(attack_case['attacks'][0]['cap_eff'].split(':',1)[1].strip(),16)==0
    assert any(event['event']=='identity' and event['target_events']['frozen']=='1' for event in attack_case['events'])
    result['premature_unpause_signal_risk_verified']=True
    result['old_prototype_stopped']=[]
    for proof_path in (ROOT/'work/snapshot-prototype').glob('snapshot-prototype-*/evidence.json'):
        old_proof=json.loads(proof_path.read_text(encoding='utf-8'))
        for identity in old_proof.get('containers',[]):
            container=client.containers.get(identity['id']);state=container.attrs['State']
            assert container.attrs['Config']['Labels']['snapshot-prototype.run']==old_proof['run']
            assert not any(state.get(key) for key in ('Running','Paused','Restarting','Pid')) and state['Status']=='exited'
            result['old_prototype_stopped'].append(container.id)
    assert len(result['old_prototype_stopped'])==9
    baseline=json.loads((WORK/'protection-baseline.json').read_text())
    db=Path('C:/Users/user/Desktop/GPU_RENT/db.sqlite3')
    assert db.stat().st_size==baseline['original_db_bytes'] and hashlib.sha256(db.read_bytes()).hexdigest()==baseline['original_db_sha256']
    old=Path('C:/Users/user/Documents/Codex/2026-10-22/gpu-rent-readme-simulation-md-gpu/outputs/GPU_RENT_JUPYTER')
    assert all(hashlib.sha256((old/row['relative']).read_bytes()).hexdigest()==row['sha256'] for row in baseline['previous_delivery_files'])
    expected=json.loads((WORK/'docker-baseline.json').read_text())
    current={'containers':{c.id for c in client.containers.list(all=True)},'volumes':{v.name for v in client.volumes.list()},
             'images':{i.id for i in client.images.list(all=True)},'networks':{n.id for n in client.networks.list()}}
    result['baseline_missing']={key:sorted(set(ids)-current[key]) for key,ids in expected.items()}
    assert not any(result['baseline_missing'][key] for key in ('containers','volumes','images'))
    result['default_bridge_current_id']=client.networks.get('bridge').id
    result['deployment_states']=[]
    for suffix in ('727048e21f0847d780741f540037aa55','26dc5cb8806448bdac97b3419360cd70'):
        resources=json.loads((WORK/'installations'/('jupyter-'+suffix)/'resources.json').read_text())
        states={key:client.containers.get(resources[key]).attrs['State']['Status'] for key in ('web_container_id','ingress_container_id')}
        deployment_networks={key:client.networks.get(resources[key]).attrs for key in ('front_network','backend_network')}
        assert deployment_networks['front_network']['Internal'] is False
        assert deployment_networks['backend_network']['Internal'] is True
        assert deployment_networks['backend_network']['Options']['com.docker.network.bridge.gateway_mode_ipv4']=='isolated'
        result['deployment_states'].append({'namespace':'nb-'+suffix,'states':states,
            'original_front_backend_ids_retained':True})
    result['status']=('PASS_PROTOTYPE_WITH_NETWORK_BASELINE_DIFFERENCE' if result['baseline_missing']['networks']
                      else 'PASS_SCOPED_VERIFICATION')
finally:
    client.close();(WORK/'reader-independent-verification-with-signal.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({key:result.get(key) for key in ('status','retained_stopped_containers','baseline_missing','deployment_states')}))
