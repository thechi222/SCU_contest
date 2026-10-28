"""Host-only end-to-end fixtures and revocation checks on a marked NEW DB."""
import asyncio
import hashlib
from http.client import IncompleteRead
import json
import re
import ssl
import time
from urllib.parse import urlencode,urlsplit
import uuid

from tools.local_https import LoopbackHTTPSConnection

LARGE_BYTES=48*1024*1024


def derived_password(account,kind):
    return hashlib.sha256((account['password']+':'+kind).encode()).hexdigest()


def fixture_command(web,namespace,operation,*,runtime_id=''):
    if not re.fullmatch(r'nb-[a-f0-9]{32}',namespace): raise ValueError('Invalid test namespace')
    if runtime_id and not re.fullmatch(r'[a-f0-9]{32}',runtime_id): raise ValueError('Invalid test runtime')
    setup=f'''
import hashlib,json
from pathlib import Path
from django.conf import settings
from django.contrib.auth import get_user_model
from tools.jupyter_support import load_jupyter_run
from rentals.models import Rental
from notebooks.models import NotebookRuntime
from django.db.models import F
identity=load_jupyter_run(settings.JUPYTER_RUN_DIR)
assert Path(settings.DATABASES['default']['NAME'])==identity['database']
assert identity['namespace']=={namespace!r}==settings.GPU_DOCKER_NAMESPACE
account=json.loads((Path(settings.GPU_JUPYTER_SECRETS_DIR)/'test-account.json').read_text())
User=get_user_model()
'''
    if operation=='second-owner':
        body="assert not Rental.objects.exists() and User.objects.count()==1\nUser.objects.create_user('cpu-other',password=hashlib.sha256((account['password']+':second-owner').encode()).hexdigest())"
    elif operation=='change-password':
        body="user=User.objects.get(username=account['username'])\nuser.set_password(hashlib.sha256((account['password']+':changed-password').encode()).hexdigest())\nuser.save(update_fields=['password'])"
    elif operation=='generation':
        body=f"assert NotebookRuntime.objects.filter(pk={runtime_id!r},namespace={namespace!r},rental__user__username=account['username']).update(generation=F('generation')+1)==1"
    else: raise ValueError('Unknown test fixture operation')
    result=web.exec_run(['python','/app/manage.py','shell','--settings=config.jupyter_settings','-c',setup+body],
                        user='10001:10001')
    if result.exit_code: raise ValueError('Marked test database refused '+operation)


def launch_owner(browser,rental_id,*,replay=False):
    status,_,page=browser.form(f'/notebooks/rentals/{rental_id}/launch/',{})
    if status!=200: raise ValueError('Owner launch failed')
    target=re.search(rb'action="(https://[a-f0-9]{32}\.nb\.localhost:[0-9]+/__launch)"',page)
    grant=re.search(rb'name="grant" value="([A-Za-z0-9_-]{43})"',page)
    if target is None or grant is None: raise ValueError('Launch form invalid')
    url=target.group(1).decode()
    body=urlencode({'grant':grant.group(1).decode()}).encode()
    headers={'Origin':browser.origin,'Content-Type':'application/x-www-form-urlencoded'}
    if browser.request(url,'POST',body,headers)[0]!=200: raise ValueError('Launch redemption failed')
    if replay and browser.request(url,'POST',body,headers)[0]!=403: raise ValueError('Grant replay was accepted')
    return url.rsplit('/',1)[0]


async def revoked_socket(browser,origin,trigger):
    import aiohttp
    from tools.local_https import LocalhostResolver
    headers={'Cookie':browser.cookie_header(origin+'/lab'),'Origin':origin,
             'X-XSRFToken':browser.cookie('_xsrf',urlsplit(origin).hostname)}
    context=ssl.create_default_context(cafile=str(browser.ca))
    context.verify_flags|=ssl.VERIFY_X509_STRICT
    async with aiohttp.ClientSession(headers=headers,trust_env=False,
            connector=aiohttp.TCPConnector(ssl=context,resolver=LocalhostResolver()),
            cookie_jar=aiohttp.DummyCookieJar(),timeout=aiohttp.ClientTimeout(total=20)) as client:
        async with client.post(origin+'/api/kernels',json={'name':'python3'}) as response:
            if response.status!=201: raise ValueError('Revocation test kernel creation failed')
            kernel=(await response.json())['id']
        async with client.ws_connect(origin+f'/api/kernels/{kernel}/channels',max_msg_size=65536) as ws:
            message_id=uuid.uuid4().hex
            await ws.send_json({'channel':'shell','header':{'msg_id':message_id,'session':uuid.uuid4().hex,
                'msg_type':'kernel_info_request','username':'e2e-revocation','version':'5.3'},
                'parent_header':{},'metadata':{},'content':{},'buffers':[]})
            async with asyncio.timeout(10):
                while True:
                    event=await ws.receive()
                    if event.type!=aiohttp.WSMsgType.TEXT: raise ValueError('Revocation socket was not initially usable')
                    if json.loads(event.data).get('parent_header',{}).get('msg_id')==message_id: break
            began=time.monotonic()
            await asyncio.to_thread(trigger)
            async with asyncio.timeout(4):
                while True:
                    event=await ws.receive()
                    if event.type in {aiohttp.WSMsgType.CLOSE,aiohttp.WSMsgType.CLOSED,aiohttp.WSMsgType.ERROR}: break
            elapsed=time.monotonic()-began
            if elapsed>4: raise ValueError('Revoked socket exceeded the close tolerance')
            return {'closed':True,'seconds':elapsed,'close_code':ws.close_code,
                    'kernel_id':kernel,'trigger_monotonic':began}


def delete_test_kernel(browser,origin,kernel):
    status,_,_=browser.request(origin+'/api/kernels/'+kernel,'DELETE',b'',
        {'Origin':origin,'X-XSRFToken':browser.cookie('_xsrf',urlsplit(origin).hostname)})
    if status!=204: raise ValueError('Authorized test kernel cleanup failed')


def prime_long_http(browser,origin):
    url=urlsplit(origin)
    context=ssl.create_default_context(cafile=str(browser.ca))
    context.verify_flags|=ssl.VERIFY_X509_STRICT
    connection=LoopbackHTTPSConnection(url.hostname,url.port,context=context,timeout=6)
    connection.request('GET','/files/e2e-stream.bin',headers={'Cookie':browser.cookie_header(origin+'/files/e2e-stream.bin')})
    response=connection.getresponse()
    if response.status!=200 or response.read(1)!=b'z':
        connection.close();raise ValueError('Long HTTP was not initially authorized')
    return connection,response


def finish_long_http(connection,response,trigger_monotonic):
    try:
        try: remainder=response.read(LARGE_BYTES+1);count=1+len(remainder)
        except IncompleteRead as exc: count=1+len(exc.partial)
        elapsed=time.monotonic()-trigger_monotonic
        if count>=LARGE_BYTES or elapsed>4:
            raise ValueError('In-flight long HTTP did not stop within the revoke tolerance')
        return {'closed':True,'received_bytes':count,'expected_full_bytes':LARGE_BYTES,'seconds':elapsed}
    finally:
        response.close();connection.close()
