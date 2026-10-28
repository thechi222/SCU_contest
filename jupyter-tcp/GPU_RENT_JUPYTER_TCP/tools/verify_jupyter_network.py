"""Controlled local boundary qualification; no platform Rental or ready report.

Uses a NEW unused deployment. Two CPU runtime fixtures are retained stopped.
This namespace must not later be reused by the fresh-namespace E2E tool.
No firewall/DNS/daemon changes and no LAN listener are made.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import sys
import threading
import time
import uuid

PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from gpu_hosts.jupyter_stop_executor import JupyterStopExecutor
from gpu_hosts.workspace_store import write_private
from tools.jupyter_deploy import load_prepared,registered_executor,verify_ingress
from tools.jupyter_validation_cleanup import confirm_fixture_stops

PROBE='''
import json,socket,sys
rows=[]
for item in json.loads(sys.argv[1]):
    value=dict(item,connected=False,proof_matched=False)
    try:
        with socket.create_connection((item['address'],item['port']),timeout=0.7) as stream:
            value['connected']=True
            if item.get('proof'):
                value['proof_matched']=stream.recv(128).decode('ascii')==item['proof']
    except OSError as exc:
        value['error_type']=type(exc).__name__
    rows.append(value)
print(json.dumps(rows))
'''


def private(value):
    address=ipaddress.ip_address(value)
    return address.version==4 and any(address in ipaddress.ip_network(net)
        for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def probe(container,items):
    result=container.exec_run(['python','-I','-c',PROBE,json.dumps(items)])
    if result.exit_code or len(result.output)>65536:
        raise ValueError('Bounded network probe did not complete')
    return json.loads(result.output)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir',type=Path,required=True)
    parser.add_argument('--evidence-dir',type=Path,required=True)
    args=parser.parse_args()
    if not args.evidence_dir.is_absolute() or args.evidence_dir.exists():
        raise ValueError('Use a new absolute evidence directory')
    args.evidence_dir.mkdir(parents=True,exist_ok=False)
    import docker
    client=None;namespace=None
    report={'status':'BLOCKED','scope':'controlled-local-boundaries',
            'not_run':['independent LAN source and controlled second LAN host'],
            'rental_ready':False,'probes':{},'fixtures':[],'resource_deletion':False}
    created=[];timer=None;server=None;code=2;cleanup_lock=threading.Lock()
    def stop_fixtures():
        with cleanup_lock:
            if not created: return {'all_confirmed':True,'results':[],'unconfirmed':[]}
            stopper_client=None
            try:
                stopper_client=docker.from_env(timeout=5)
                stopper=JupyterStopExecutor(client=stopper_client,namespace=namespace)
                return confirm_fixture_stops(stopper_client,stopper,created)
            except Exception as exc:
                return {'all_confirmed':False,'results':[], 'unconfirmed':list(created),
                        'error':type(exc).__name__+': '+str(exc)[:200]}
            finally:
                if stopper_client is not None:
                    try: stopper_client.close()
                    except Exception: pass  # Transport disposal cannot change recorded stop evidence.
    def deadline_stop():
        result=stop_fixtures()
        write_private(args.evidence_dir/'deadline-stop.json',json.dumps(result,indent=2).encode())
    try:
        client=docker.from_env(timeout=25)
        data=load_prepared(args.run_dir);namespace=data['namespace']
        verify_ingress(client,args.run_dir)
        executor=registered_executor(client,args.run_dir)
        if client.containers.list(all=True,filters={'label':[
                'gpu-rent.namespace='+namespace,'gpu-rent.profile=jupyter-cpu-v1']}):
            raise ValueError('Boundary qualification requires a new unused namespace')
        # A loopback-only listener proves an actual Host path without opening LAN.
        marker=secrets.token_hex(24)
        class Handler(socketserver.BaseRequestHandler):
            def handle(self): self.request.sendall(marker.encode('ascii'))
        server=socketserver.ThreadingTCPServer(('127.0.0.1',0),Handler)
        server.daemon_threads=True
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.1},daemon=True)
        thread.start();port=server.server_address[1]
        with socket.create_connection(('127.0.0.1',port),timeout=1) as control:
            if control.recv(128).decode()!=marker: raise ValueError('Host listener positive control failed')
        settings=json.loads((Path(os.environ['APPDATA'])/'Docker/settings-store.json').read_text(encoding='utf-8'))
        if settings.get('ExposeDockerAPIOnTCP2375') is not False:
            raise ValueError('Docker TCP exposure is not explicitly disabled')
        subnet=ipaddress.ip_network(settings['VpnkitCIDR'])
        if subnet.version!=4 or not private(str(subnet.network_address)):
            raise ValueError('Unexpected Docker Desktop private subnet')
        host_addresses={row[4][0] for row in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET)
                        if private(row[4][0])}
        host_addresses|={str(subnet.broadcast_address-1),str(subnet.network_address+1)}
        host_rows=probe(executor.ingress,[{'address':address,'port':port,'proof':marker}
                                         for address in sorted(host_addresses)])
        report['probes']['ingress_to_host_controls']=host_rows
        matched=[row['address'] for row in host_rows if row['proof_matched']]
        if not matched: raise ValueError('No actual Host listener path was proven; cannot infer isolation from DNS failure')
        host_address=matched[0]
        with socket.create_connection(('1.1.1.1',443),timeout=3): pass
        internet={'address':'1.1.1.1','port':443}
        nat_rows=probe(executor.ingress,[internet])
        report['probes']['ingress_to_internet']=nat_rows
        if not nat_rows[0]['connected']: raise ValueError('Ingress Internet positive control was not reachable')
        gateways=set(host_addresses)
        for network in (client.networks.get(executor.network_ids['front']),client.networks.get('bridge')):
            gateways.update(row['Gateway'] for row in network.attrs.get('IPAM',{}).get('Config',[]) if row.get('Gateway'))
        management=[{'address':address,'port':p} for address in sorted(gateways) for p in (2375,2376)]
        timer=threading.Timer(180,deadline_stop);timer.daemon=True;timer.start()
        for rental_id in (900000001,900000002):
            runtime_id=uuid.uuid4().hex
            # Persist intent BEFORE create; recover even if its response is lost.
            row={'rental_id':rental_id,'runtime_id':runtime_id,'container_id':''}
            created.append(row)
            fixture_path=args.evidence_dir/('fixture-'+str(rental_id)+'.json')
            write_private(fixture_path,json.dumps(row).encode())
            try:
                state=executor.start_runtime(rental_id=rental_id,runtime_id=runtime_id,
                    token=secrets.token_urlsafe(32),hostname=runtime_id+'.nb.localhost',deadline=time.time()+180)
            finally:
                fixture=executor._lookup(rental_id)
                if fixture is not None:
                    executor._check_runtime(rental_id,runtime_id,fixture)
                    row['container_id']=fixture.id
                    write_private(fixture_path,json.dumps(row).encode())
            created[-1]['upstream']=state.upstream
        report['fixtures']=created
        containers={'ingress':executor.ingress,'web':executor.web,
                    'rental_a':client.containers.get(created[0]['container_id']),
                    'rental_b':client.containers.get(created[1]['container_id'])}
        for role,container in containers.items():
            rows=probe(container,management)
            report['probes'][role+'_to_docker_endpoints']=rows
            if any(row['connected'] for row in rows):
                raise AssertionError(role+' can reach a Docker management TCP candidate')
        host_target={'address':host_address,'port':port,'proof':marker}
        for role in ('web','rental_a','rental_b'):
            rows=probe(containers[role],[host_target,internet])
            report['probes'][role+'_egress']=rows
            if any(row['connected'] for row in rows): raise AssertionError(role+' has unexpected Host/Internet egress')
        upstreams=[{'address':row['upstream'],'port':8888} for row in created]
        positive=probe(executor.web,upstreams)
        report['probes']['web_to_both_rentals']=positive
        if not all(row['connected'] for row in positive): raise ValueError('Same-network Jupyter positive control failed')
        for role,target in (('rental_a',upstreams[1]),('rental_b',upstreams[0])):
            rows=probe(containers[role],[target])
            report['probes'][role+'_cross_rental']=rows
            if rows[0]['connected']: raise AssertionError('Cross-rental direct TCP was reachable')
        rows=probe(executor.ingress,upstreams)
        report['probes']['ingress_to_rentals']=rows
        if any(row['connected'] for row in rows): raise AssertionError('Ingress can directly reach Jupyter')
        target={'address':executor.ingress.attrs['NetworkSettings']['Networks'][namespace+'-backend']['IPAddress'],'port':8443}
        if not probe(executor.web,[target])[0]['connected']: raise ValueError('Backend ingress positive control failed')
        rows=probe(containers['rental_a'],[target])
        report['probes']['rental_to_ingress_backend']=rows
        if rows[0]['connected']: raise AssertionError('Notebook can directly reach ingress backend')
        report.update(status='PASS',namespace=namespace,host_control_address=host_address,
                      docker_tcp_setting=False,notes='TCP management candidates unavailable; no claim that absent listeners prove firewall isolation')
        code=0
    except AssertionError as exc:
        report.update(status='FAIL',reason=str(exc));code=1
    except Exception as exc:
        report.update(status='BLOCKED',error_type=type(exc).__name__,reason=str(exc)[:300]);code=2
    finally:
        try:
            report['cleanup']=stop_fixtures()
            report['fixtures']=created
            report['confirmed_stopped']={row['container_id']:row['confirmed_stopped']
                                         for row in report['cleanup']['results']}
            if not report['cleanup']['all_confirmed']:
                report.update(status='FAIL',reason='Fixture stop not confirmed; inspect cleanup.unconfirmed for recovery')
                code=1
        finally:
            if timer: timer.cancel()
            try:
                if server: server.shutdown();server.server_close()
                if client is not None: client.close()
            finally:
                write_private(args.evidence_dir/'summary.json',json.dumps(report,indent=2).encode())
                print(json.dumps({k:report.get(k) for k in ('status','reason','namespace','scope','not_run')}))
    return code


if __name__=='__main__': raise SystemExit(main())
