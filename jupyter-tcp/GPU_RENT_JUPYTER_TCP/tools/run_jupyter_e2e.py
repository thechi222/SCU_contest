"""Real TLS HTTP + proxy WebSocket E2E on an already isolated, NEW deployment.

Engine/profile preflight is mandatory. Browser trust/SameSite UI remains a separate
manual check. No deletion, original database access, gate override or verify=False.
"""
import argparse
import asyncio
from http.cookiejar import CookieJar
import io
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode,urlsplit
from urllib.request import HTTPCookieProcessor,HTTPSHandler,ProxyHandler,Request,build_opener
import zipfile
PROJECT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(PROJECT))
from gpu_hosts.agent_worker import _NoRedirect
from tools.jupyter_deploy import preflight,load_prepared,enable_policy,registered_executor,verify_ingress
from tools.http_e2e_support import require_terminated
from tools.local_https import LoopbackHTTPSHandler,LocalhostResolver
from tools.jupyter_ws_v1 import encode_v1,decode_v1,PROTOCOL
from tools.jupyter_e2e_checks import (LARGE_BYTES,derived_password,fixture_command,launch_owner,
    revoked_socket,delete_test_kernel,prime_long_http,finish_long_http)
from tools.jupyter_ingress import require_snapshot_qualification
from tools.jupyter_validation_cleanup import may_terminate_workers


class BrowserHTTP:
    def __init__(self,origin,ca):
        self.origin,self.ca,self.jar=origin,ca,CookieJar()
        self.opener=build_opener(ProxyHandler({}),_NoRedirect(),HTTPCookieProcessor(self.jar),
            LoopbackHTTPSHandler(context=ssl.create_default_context(cafile=str(ca))))
    def request(self,url,method='GET',body=None,headers=None):
        request=Request(url,method=method,data=body,headers=headers or {})
        try: response=self.opener.open(request,timeout=15)
        except HTTPError as exc: response=exc
        with response:
            value=response.read(91*1024*1024)
            if len(value)>90*1024*1024: raise ValueError('E2E response exceeds limit')
            return response.code,response.headers,value
    def cookie(self,name,host):
        return next(cookie.value for cookie in self.jar if cookie.name==name and cookie.domain.lstrip('.')==host)
    def cookie_header(self,url):
        request=Request(url); self.jar.add_cookie_header(request)
        return request.get_header('Cookie','')
    def form(self,path,values):
        self.request(self.origin+path)
        csrf=self.cookie('__Host-platform-csrf','127.0.0.1')
        return self.request(self.origin+path,'POST',urlencode(values|{'csrfmiddlewaretoken':csrf}).encode(),
            {'Origin':self.origin,'Referer':self.origin+path,'Content-Type':'application/x-www-form-urlencoded'})


async def kernel_exchange(client,url,*,binary=False,extra_code=''):
    import aiohttp
    from notebooks.kernel_protocol import probe_request,ProofCollector
    nonce,request=probe_request()
    request['content']['code']+=extra_code
    if binary:
        request['buffers']=[bytes(range(256))]
        request['content']['code']+='''
kernel = get_ipython().kernel
incoming = kernel.get_parent().get('buffers', [])
assert len(incoming) == 1 and bytes(incoming[0]) == bytes(range(256))
kernel.session.send(kernel.iopub_socket, 'comm_msg',
    content={'comm_id':nonce,'data':{'binary_echo':nonce}},
    parent=kernel.get_parent(),buffers=[bytes(incoming[0])])
'''
    collector=ProofCollector(nonce,request['header']['msg_id'])
    echoed=False
    async with client.ws_connect(url,protocols=[PROTOCOL] if binary else [],
                                 max_msg_size=8*1024*1024,compress=0) as ws:
        if binary:
            if ws.protocol!=PROTOCOL: raise ValueError('Binary kernel protocol was not negotiated')
            await ws.send_bytes(encode_v1(request))
        else: await ws.send_json(request)
        async with asyncio.timeout(25):
            async for event in ws:
                if event.type!=(aiohttp.WSMsgType.BINARY if binary else aiohttp.WSMsgType.TEXT):
                    raise ValueError('Kernel protocol changed or closed')
                value=decode_v1(event.data) if binary else json.loads(event.data)
                collector.feed(value)
                if (value.get('parent_header',{}).get('msg_id')==request['header']['msg_id']
                        and value.get('content',{}).get('data',{}).get('binary_echo')==nonce):
                    if value.get('buffers')!=[bytes(range(256))]:
                        raise ValueError('Binary kernel buffers changed in transit')
                    echoed=True
                if collector.reply and collector.idle: break
        proof=collector.result()
        if binary and not echoed: raise ValueError('Binary kernel buffer roundtrip was not observed')
        return proof


async def kernel_through_gateway(browser,origin):
    import aiohttp
    from notebooks.kernel_protocol import probe_request,ProofCollector
    headers={'Cookie':browser.cookie_header(origin+'/lab'),'Origin':origin,
             'X-XSRFToken':browser.cookie('_xsrf',urlsplit(origin).hostname)}
    context=ssl.create_default_context(cafile=str(browser.ca))
    async with aiohttp.ClientSession(headers=headers,trust_env=False,
            connector=aiohttp.TCPConnector(ssl=context,resolver=LocalhostResolver()),cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=30)) as client:
        async with client.post(origin+'/api/kernels',json={'name':'python3'},allow_redirects=False) as response:
            if response.status!=201: raise ValueError('Gateway kernel creation failed')
            kernel=(await response.json())['id']
        try:
            url=origin+f'/api/kernels/{kernel}/channels'
            proof=await kernel_exchange(client,url,extra_code=f"\nwith open('/workspace/e2e-stream.bin','wb') as stream: stream.write(b'z'*{LARGE_BYTES})\n")
            binary=await kernel_exchange(client,url,binary=True)
            proof.update(binary_websocket=True,binary_buffers_roundtrip=True,
                         binary_nonce_sha256=binary['nonce_sha256'])
            async with client.put(origin+'/api/contents/e2e-lesson.txt',json={
                    'type':'file','format':'text','content':'CPU JupyterLab E2E persistence'}) as response:
                if response.status not in {200,201}: raise ValueError('Workspace write failed')
            async with client.get(origin+'/api/contents/e2e-lesson.txt') as response:
                if response.status!=200 or (await response.json()).get('content')!='CPU JupyterLab E2E persistence':
                    raise ValueError('Workspace file readback failed')
            return proof
        finally:
            async with client.delete(origin+f'/api/kernels/{kernel}') as response:
                if response.status!=204: raise ValueError('Probe kernel cleanup failed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir',type=Path,required=True)
    parser.add_argument('--evidence-dir',type=Path,required=True)
    parser.add_argument('--preflight-only',action='store_true')
    options=parser.parse_args()
    if not options.evidence_dir.is_absolute(): raise ValueError('Use an absolute new evidence directory')
    options.evidence_dir.mkdir(parents=True,exist_ok=False)
    import docker
    client=None
    report={'scope':'real TLS HTTP/proxy WS; not a browser UI test','status':'BLOCKED','states':[],
            'rental_ready':False,'resource_deletion':False}
    children=[]; logs=[]; rental_id=None; web=None; stage='preflight'; code=2;policy_attempted=False
    try:
        client=docker.from_env(timeout=5)
        profile=preflight(client)
        data=load_prepared(options.run_dir)
        require_snapshot_qualification(options.run_dir)
        if options.preflight_only:
            report.update(status='PREFLIGHT_PASS',image_id=profile['image_id']); return 0
        resources=json.loads((options.run_dir/'resources.json').read_text())
        from gpu_hosts.jupyter_executor import JupyterDockerExecutor
        verify_ingress(client,options.run_dir)
        executor=registered_executor(client,options.run_dir)
        web=executor.web
        # The tool exclusively creates one new Rental; refuse a used test namespace.
        if client.containers.list(all=True,filters={'label':[
                'gpu-rent.namespace='+data['namespace'],'gpu-rent.profile=jupyter-cpu-v1']}):
            raise ValueError('This namespace already has a runtime; prepare a fresh installation')
        # Prove the marked DB is unused before scheduling/protective workers start.
        fixture_command(web,data['namespace'],'second-owner')
        for script in ('run_jupyter_watchdog.py','run_jupyter_agent.py'):
            log=(options.evidence_dir/(script+'.log')).open('w'); logs.append(log)
            children.append(subprocess.Popen([sys.executable,str(PROJECT/'tools'/script),'--run-dir',str(options.run_dir)],
                cwd=PROJECT,stdout=log,stderr=subprocess.STDOUT,
                **({'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {})))
            if script=='run_jupyter_watchdog.py':
                from gpu_hosts.jupyter_agent import watchdog_fresh
                startup=time.monotonic()+15
                while not watchdog_fresh(options.run_dir/'host-agent/journal/watchdog.json',data['namespace']):
                    if children[-1].poll() is not None or time.monotonic()>=startup:
                        raise ValueError('Separate watchdog did not become live')
                    time.sleep(0.2)
        stage='watchdog_and_policy'; deadline=time.monotonic()+20
        policy_attempted=True
        while True:
            try: enable_policy(client,options.run_dir); break
            except ValueError:
                if time.monotonic()>=deadline: raise
                time.sleep(1)
        stage='real_https_login'
        browser=BrowserHTTP(data['origin'],options.run_dir/'host-ca/ca.crt')
        account=json.loads((options.run_dir/'secrets/test-account.json').read_text())
        result=browser.form('/accounts/login/',account)
        if result[0]!=302: raise ValueError('Real HTTPS login failed')
        stage='rental_create'
        result=browser.form('/rentals/',{'framework':'jupyter_cpu','min_vram_gb':1,'duration_minutes':15})
        if result[0]!=302: raise ValueError('Real HTTP Rental creation failed')
        location=result[1]['Location']
        match=re.fullmatch(r'/rentals/([1-9][0-9]*)/',location)
        if not match: raise ValueError('Unexpected Rental redirect')
        rental_id=int(match.group(1)); report['rental_id']=rental_id
        other=BrowserHTTP(data['origin'],options.run_dir/'host-ca/ca.crt')
        if other.form('/accounts/login/',{'username':'cpu-other','password':derived_password(account,'second-owner')})[0]!=302:
            raise ValueError('Second owner login failed')
        for endpoint in ('status','download'):
            if other.request(data['origin']+f'/notebooks/rentals/{rental_id}/{endpoint}/')[0]!=404:
                raise ValueError('A different owner could inspect or download this Rental')
        if other.form(f'/notebooks/rentals/{rental_id}/launch/',{})[0]!=404:
            raise ValueError('A different owner could launch this Rental')
        report['second_owner_denied']=True
        def state():
            status,_,raw=browser.request(data['origin']+f'/notebooks/rentals/{rental_id}/status/')
            if status!=200: raise ValueError('Owner status request failed')
            value=json.loads(raw)
            if not report['states'] or report['states'][-1]!=value['status']: report['states'].append(value['status'])
            return value['status']
        stage='scheduler_agent_docker_report'; deadline=time.monotonic()+150
        while state()!='ready':
            if time.monotonic()>=deadline or report['states'][-1] in {'failed','ended'}:
                raise ValueError('Runtime did not become verified ready')
            time.sleep(0.5)
        report['rental_ready']=True
        stage='owner_launch'
        runtime_origin=launch_owner(browser,rental_id,replay=True)
        if browser.request(runtime_origin+'/lab')[0]!=200: raise ValueError('Lab HTML failed')
        anonymous=BrowserHTTP(data['origin'],options.run_dir/'host-ca/ca.crt')
        if anonymous.request(runtime_origin+'/lab')[0]!=403: raise ValueError('Anonymous entry was accepted')
        stage='python_through_proxy'
        report['kernel_proof']=asyncio.run(kernel_through_gateway(browser,runtime_origin))
        report['rental_ready']=True
        for path in ('/admin/','/agent/hosts/1/heartbeat/'):
            if browser.request(data['origin']+path)[0]!=404: raise ValueError('Removed management route is reachable')
        if browser.request(data['origin']+'/notebooks/agent/hosts/1/claim/','POST',b'{}',
                           {'Content-Type':'application/json'})[0]!=403:
            raise ValueError('Browser cookie authenticated a machine API')
        report['management_routes_denied']=True
        report['revocation']={}
        stage='logout_inflight_http_and_ws'
        connection,response=prime_long_http(browser,runtime_origin)
        def logout():
            if browser.form('/accounts/logout/',{})[0]!=302: raise ValueError('Logout failed')
        try:
            revoked=asyncio.run(revoked_socket(browser,runtime_origin,logout))
            report['revocation']['logout_ws']=revoked
            report['revocation']['logout_long_http']=finish_long_http(connection,response,revoked['trigger_monotonic'])
        finally:
            response.close();connection.close()
        if browser.request(runtime_origin+'/lab')[0]!=403: raise ValueError('Logout left Notebook authorized')
        if browser.form('/accounts/login/',account)[0]!=302: raise ValueError('Owner relogin failed')
        runtime_origin=launch_owner(browser,rental_id)
        delete_test_kernel(browser,runtime_origin,revoked['kernel_id'])
        stage='password_change_inflight_ws'
        revoked=asyncio.run(revoked_socket(browser,runtime_origin,
            lambda:fixture_command(web,data['namespace'],'change-password')))
        report['revocation']['password_change_ws']=revoked
        if browser.request(runtime_origin+'/lab')[0]!=403: raise ValueError('Password change left Notebook authorized')
        changed=account|{'password':derived_password(account,'changed-password')}
        from gpu_hosts.workspace_store import write_private
        write_private(options.run_dir/'secrets/e2e-current-account.json',json.dumps(changed).encode())
        if browser.form('/accounts/login/',changed)[0]!=302: raise ValueError('Changed-password login failed')
        runtime_origin=launch_owner(browser,rental_id)
        delete_test_kernel(browser,runtime_origin,revoked['kernel_id'])
        stage='generation_inflight_ws'
        runtime_id=urlsplit(runtime_origin).hostname.split('.')[0]
        revoked=asyncio.run(revoked_socket(browser,runtime_origin,
            lambda:fixture_command(web,data['namespace'],'generation',runtime_id=runtime_id)))
        report['revocation']['generation_ws']=revoked
        if browser.request(runtime_origin+'/lab')[0]!=403: raise ValueError('Old gateway generation remained authorized')
        runtime_origin=launch_owner(browser,rental_id)
        delete_test_kernel(browser,runtime_origin,revoked['kernel_id'])
        matches=client.containers.list(all=True,filters={'label':['gpu-rent.namespace='+data['namespace'],
            'gpu-rent.rental-id='+str(rental_id)]})
        if len(matches)!=1: raise ValueError('Rental container count differs from one')
        runtime=matches[0]; runtime.reload()
        report['container_id']=runtime.id; report['container_name']=runtime.name
        report['security_evidence']=executor.security_evidence(rental_id,runtime.attrs['Config']['Labels']['gpu-rent.runtime-id'],runtime.id)
        stage='forced_expiry_and_confirmed_stop'
        def expire():
            result=web.exec_run(['python','/app/manage.py','expire_jupyter_e2e','--rental-id',str(rental_id),
                                 '--settings=config.jupyter_settings'],user='10001:10001')
            if result.exit_code!=0: raise ValueError('Test-only expiry command refused')
        report['revocation']['expiry_ws']=asyncio.run(revoked_socket(browser,runtime_origin,expire))
        deadline=time.monotonic()+60
        while state()!='ended':
            if time.monotonic()>=deadline: raise ValueError('Stop confirmation did not reach ended')
            time.sleep(0.5)
        report['terminated']=require_terminated(runtime)
        if browser.request(runtime_origin+'/lab')[0]!=403: raise ValueError('Expired entry remained open')
        status,_,saved=browser.request(data['origin']+f'/notebooks/rentals/{rental_id}/download/')
        if status!=200 or zipfile.ZipFile(io.BytesIO(saved)).read('e2e-lesson.txt')!=b'CPU JupyterLab E2E persistence':
            raise ValueError('Saved workspace download failed')
        report.update(status='PASS',retained_container=runtime.id); code=0
    except Exception as exc:
        report.update(status='BLOCKED' if stage=='preflight' else 'FAIL',stage=stage,error_type=type(exc).__name__)
        if stage=='preflight': report['reason']=str(exc)[:300]
        code=2 if stage=='preflight' else 1
    finally:
        if may_terminate_workers(policy_attempted=policy_attempted,status=report.get('status')):
            for process in children:
                process.terminate(); process.wait(timeout=10)
        else:
            report['retained_worker_pids']=[process.pid for process in children if process.poll() is None]
            report['recovery']='Keep watchdog running; inspect this new namespace. No container was removed.'
        for log in logs: log.close()
        if client is not None: client.close()
        (options.evidence_dir/'summary.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps({k:report.get(k) for k in ('status','stage','reason','container_id')}))
    return code


if __name__=='__main__': raise SystemExit(main())
