"""ASGI gateway: authorization on every request and every second of a socket."""
import asyncio
from http.cookies import SimpleCookie
import ipaddress
import secrets
from urllib.parse import parse_qs
import aiohttp
from asgiref.sync import sync_to_async
from django.conf import settings
from .access import authorize_runtime, redeem_grant, runtime_from_host, digest
from .proxy_policy import valid_route, upstream_headers

HTTP_SLOTS = asyncio.Semaphore(4)
WS_SLOTS = asyncio.Semaphore(16)
MAX_BODY = 8*1024*1024
MAX_RESPONSE = 90*1024*1024


async def current_access(cookie,host):
    return await sync_to_async(authorize_runtime,thread_sensitive=True)(cookie,host)


async def guarded_http(operation,cookie,host):
    async def guard():
        while True:
            await asyncio.sleep(1)
            await current_access(cookie,host)
    tasks=[asyncio.create_task(operation()),asyncio.create_task(guard())]
    try:
        done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
        for task in done: task.result()
    finally:
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


def upstream_url(route,path,query):
    address = ipaddress.ip_address(route.upstream)
    if address.version != 4 or not any(address in ipaddress.ip_network(net)
            for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('Only attested private endpoints are allowed')
    return f'http://{address}:8888'+path.decode('ascii')+('?' + query.decode('ascii') if query else '')


async def reply(send,status,body=b'',headers=None):
    await send({'type':'http.response.start','status':status,'headers':[
        (b'cache-control',b'no-store'),(b'referrer-policy',b'no-referrer'),
        (b'x-content-type-options',b'nosniff'),*(headers or [])]})
    if not body:
        await send({'type':'http.response.body','body':b''})
    else:
        for offset in range(0,len(body),65536):
            await send({'type':'http.response.body','body':body[offset:offset+65536],
                        'more_body':offset+65536<len(body)})


async def request_body(receive,limit=MAX_BODY):
    output=bytearray()
    async with asyncio.timeout(15):
        while True:
            message=await receive()
            if message['type']=='http.disconnect': raise ValueError('Disconnected')
            if message['type']!='http.request': raise ValueError('Invalid request')
            output.extend(message.get('body',b''))
            if len(output)>limit: raise ValueError('Body limit exceeded')
            if not message.get('more_body'): return bytes(output)


def headers_for(scope):
    output={}
    if sum(len(k)+len(v) for k,v in scope['headers'])>16384:
        raise ValueError('Header budget exceeded')
    for key,value in scope['headers']:
        name=key.decode('ascii').lower()
        if name in output and name in {'host','cookie','origin','authorization','x-xsrftoken','content-length'}:
            raise ValueError('Ambiguous security header')
        output[name]=value.decode('latin-1')
    return output


async def bootstrap(scope,receive,send,headers):
    if (scope.get('method')!='POST' or scope.get('query_string')
            or headers.get('origin')!=settings.JUPYTER_PLATFORM_ORIGIN
            or headers.get('content-type','').split(';')[0]!='application/x-www-form-urlencoded'):
        return await reply(send,403)
    values=parse_qs((await request_body(receive,4096)).decode('ascii'),strict_parsing=True,max_num_fields=1)
    if set(values)!={'grant'} or len(values['grant'])!=1: raise ValueError('Invalid launch body')
    cookie,csrf=await sync_to_async(redeem_grant,thread_sensitive=True)(values['grant'][0],headers['host'])
    # A loaded runtime document gives Strict cookies a same-site navigation.
    # HTTP redirect chains can retain the original cross-site context.
    await reply(send,200,b'<!doctype html><meta charset="utf-8"><title>Notebook</title>'
        b'<a href="/lab" rel="noopener">Open JupyterLab</a>',headers=[(b'content-type',b'text/html; charset=utf-8'),
        (b'content-security-policy',b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"),
        (b'set-cookie',('__Host-nb-session='+cookie+'; Path=/; Secure; HttpOnly; SameSite=Strict').encode()),
        (b'set-cookie',('_xsrf='+csrf+'; Path=/; Secure; SameSite=Strict').encode())])


async def proxy_application(scope,receive,send):
    websocket=scope['type']=='websocket'
    started=finished=False
    original_send=send
    async def tracked_send(event):
        nonlocal started,finished
        if event['type']=='http.response.start': started=True
        if event['type']=='http.response.body' and not event.get('more_body'): finished=True
        await original_send(event)
    send=tracked_send
    try:
        headers=headers_for(scope)
        host=headers.get('host','')
        runtime_from_host(host)
        if scope.get('scheme') not in {'https','wss'}: raise ValueError('TLS required')
        path=scope.get('raw_path',b''); query=scope.get('query_string',b'')
        if not websocket and path==b'/__launch':
            return await bootstrap(scope,receive,send,headers)
        if not valid_route(scope.get('method','GET'),path,query,websocket=websocket):
            raise ValueError('Route is outside Notebook allowlist')
        jar=SimpleCookie(); jar.load(headers.get('cookie',''))
        cookie=jar['__Host-nb-session'].value
        route=await current_access(cookie,host)
        # Jupyter skips XSRF for token-authenticated proxy requests; enforce it here.
        if websocket or scope.get('method') not in {'GET','HEAD'}:
            xsrf=jar['_xsrf'].value
            if (headers.get('origin')!=route.origin
                    or not secrets.compare_digest(digest(xsrf),route.csrf_digest)
                    or not websocket and not secrets.compare_digest(headers.get('x-xsrftoken',''),xsrf)):
                raise ValueError('Notebook origin/XSRF check failed')
        outbound=upstream_headers(headers,route.token,route.origin)
        url=upstream_url(route,path,query)
        async with aiohttp.ClientSession(headers=outbound,trust_env=False,
                cookie_jar=aiohttp.DummyCookieJar(),auto_decompress=False,
                timeout=aiohttp.ClientTimeout(total=30)) as client:
            if websocket:
                async with WS_SLOTS:
                    first=await receive()
                    if first['type']!='websocket.connect': raise ValueError('Invalid socket handshake')
                    protocols=scope.get('subprotocols',[])
                    if any(p!='v1.kernel.websocket.jupyter.org' for p in protocols):
                        raise ValueError('Unsupported kernel protocol')
                    async with client.ws_connect(url,protocols=protocols,max_msg_size=MAX_BODY,
                            autoping=True,compress=0) as upstream:
                        await send({'type':'websocket.accept','subprotocol':upstream.protocol})
                        async def browser_to_runtime():
                            while True:
                                event=await receive()
                                if event['type']=='websocket.disconnect': return
                                if event['type']!='websocket.receive': raise ValueError('Invalid socket event')
                                await current_access(cookie,host)
                                value=event.get('bytes')
                                if value is not None:
                                    if len(value)>MAX_BODY: raise ValueError('Frame exceeds limit')
                                    await upstream.send_bytes(value)
                                else:
                                    value=event.get('text','')
                                    if len(value.encode())>MAX_BODY: raise ValueError('Frame exceeds limit')
                                    await upstream.send_str(value)
                        async def runtime_to_browser():
                            async for event in upstream:
                                await current_access(cookie,host)
                                if event.type==aiohttp.WSMsgType.BINARY:
                                    await send({'type':'websocket.send','bytes':event.data})
                                elif event.type==aiohttp.WSMsgType.TEXT:
                                    await send({'type':'websocket.send','text':event.data})
                                else: return
                        async def revoke_guard():
                            while True:
                                await asyncio.sleep(1)
                                await current_access(cookie,host)
                        tasks=[asyncio.create_task(f()) for f in
                               (browser_to_runtime,runtime_to_browser,revoke_guard)]
                        try:
                            done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                            for task in done: task.result()
                        finally:
                            for task in tasks: task.cancel()
                            await asyncio.gather(*tasks,return_exceptions=True)
                        await send({'type':'websocket.close','code':1000})
                        return
            async def forward_http():
                async with HTTP_SLOTS:
                    body=await request_body(receive)
                    await current_access(cookie,host)
                    async with client.request(scope['method'],url,data=body,allow_redirects=False) as response:
                        raw=bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            raw.extend(chunk)
                            if len(raw)>MAX_RESPONSE: raise ValueError('Response limit exceeded')
                        await current_access(cookie,host)
                        if response.headers.get('Content-Encoding','identity')!='identity':
                            raise ValueError('Unexpected upstream encoding')
                        if 'text/html' in response.headers.get('Content-Type','') and route.token.encode() in raw:
                            raise ValueError('Upstream page contains a private credential')
                        output=[]
                        for name in ('Content-Type','Content-Range','Accept-Ranges','ETag','Last-Modified'):
                            if name in response.headers: output.append((name.lower().encode(),response.headers[name].encode('latin-1')))
                        location=response.headers.get('Location')
                        if location:
                            path_part,_,query_part=location.partition('?')
                            if not valid_route('GET',path_part.encode(),query_part.encode()):
                                raise ValueError('Unsafe upstream redirect')
                            output.append((b'location',location.encode('ascii')))
                        output.append((b'content-security-policy',
                            b"default-src 'self' blob: data:; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'"))
                        await reply(send,response.status,bytes(raw),output)
            return await guarded_http(forward_http,cookie,host)
    except Exception:
        if websocket:
            await send({'type':'websocket.close','code':4403})
        elif not started:
            await reply(send,403)
        elif not finished:
            await send({'type':'http.response.body','body':b'','more_body':False})
