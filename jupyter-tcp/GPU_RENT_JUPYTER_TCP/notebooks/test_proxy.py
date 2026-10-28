"""Proxy uses real upstream HTTP/WS sockets; only database authorization is replaced."""
import asyncio
import importlib
import importlib.util
import unittest
from unittest.mock import AsyncMock, patch
from aiohttp import web
from django.apps import apps
from unittest import skipUnless


@skipUnless(apps.is_installed('notebooks'),'Opt-in settings required')
class ProxyWireTests(unittest.IsolatedAsyncioTestCase):
    async def test_revoked_during_slow_upload_never_dispatches_a_late_mutation(self):
        sent=[]
        async def receive():
            await asyncio.sleep(1.5)
            return {'type':'http.request','body':b'{}','more_body':False}
        async def send(value): sent.append(value)
        task=asyncio.create_task(self.module.proxy_application(self.scope(method='POST'),receive,send))
        await asyncio.sleep(0.2)
        self.current.side_effect=ValueError('revoked')
        await asyncio.wait_for(task,3)
        self.assertEqual(sent[0]['status'],403)
        self.assertEqual(self.observed,[])
    async def asyncSetUp(self):
        self.assertIsNotNone(importlib.util.find_spec('notebooks.proxy'),'HTTP/binary WS gateway must exist')
        self.module = importlib.import_module('notebooks.proxy')
        from .access import RuntimeAccess, digest
        self.csrf, self.cookie = 'x'*43, 's'*43
        self.host = 'a'*32+'.nb.localhost:8443'
        self.route = RuntimeAccess('a'*32,'172.30.0.3',1,'private-upstream-token',digest(self.csrf),'https://'+self.host)
        self.observed = []
        async def upstream(request):
            self.observed.append(dict(request.headers))
            if request.path.endswith('/channels'):
                ws = web.WebSocketResponse(protocols=['v1.kernel.websocket.jupyter.org'])
                await ws.prepare(request)
                async for message in ws:
                    if message.type == web.WSMsgType.BINARY: await ws.send_bytes(message.data)
                    elif message.type == web.WSMsgType.TEXT: await ws.send_str(message.data)
                return ws
            return web.Response(body=b'python-ok',headers={'Set-Cookie':'upstream=credential','Content-Type':'text/plain'})
        app = web.Application(); app.router.add_route('*','/{path:.*}',upstream)
        self.runner = web.AppRunner(app,access_log=None); await self.runner.setup()
        site = web.TCPSite(self.runner,'127.0.0.1',0); await site.start()
        base = 'http://127.0.0.1:'+str(site._server.sockets[0].getsockname()[1])
        self.auth = patch.object(self.module,'current_access',new_callable=AsyncMock)
        self.current = self.auth.start(); self.current.return_value = self.route
        self.url = patch.object(self.module,'upstream_url',side_effect=lambda route,path,query:base+path.decode()+('?' + query.decode() if query else ''))
        self.url.start()

    async def asyncTearDown(self):
        if hasattr(self,'runner'): await self.runner.cleanup()
        if hasattr(self,'auth'): self.auth.stop(); self.url.stop()

    def scope(self,path=b'/api/kernels',method='GET',ws=False,origin=None):
        return {'type':'websocket' if ws else 'http','scheme':'wss' if ws else 'https',
            'method':method,'path':path.decode(),'raw_path':path,'query_string':b'',
            'subprotocols':['v1.kernel.websocket.jupyter.org'] if ws else [],
            'headers':[(b'host',self.host.encode()),(b'cookie',('__Host-nb-session='+self.cookie+'; _xsrf='+self.csrf).encode()),
                       (b'origin',(origin or self.route.origin).encode()),(b'x-xsrftoken',self.csrf.encode())]}

    async def test_real_http_strips_cookie_and_authorization_and_upstream_set_cookie(self):
        incoming = asyncio.Queue(); await incoming.put({'type':'http.request','body':b'','more_body':False})
        sent=[]
        async def send(value): sent.append(value)
        await self.module.proxy_application(self.scope(),incoming.get,send)
        self.assertEqual(sent[0]['status'],200)
        self.assertEqual(sent[-1]['body'],b'python-ok')
        self.assertFalse(any(k.lower()==b'set-cookie' for k,v in sent[0]['headers']))
        self.assertEqual(self.observed[0]['Authorization'],'token private-upstream-token')
        self.assertNotIn('Cookie',self.observed[0])

    async def test_cross_origin_mutation_is_denied_before_upstream(self):
        sent=[]
        async def send(value): sent.append(value)
        async def receive(): return {'type':'http.request','body':b'{}','more_body':False}
        await self.module.proxy_application(self.scope(method='POST',origin='https://evil.example'),receive,send)
        self.assertEqual(sent[0]['status'],403)
        self.assertEqual(self.observed,[])

    async def test_binary_websocket_echo_and_active_revocation(self):
        path=b'/api/kernels/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/channels'
        incoming=asyncio.Queue(); sent=[]; echoed=asyncio.Event()
        await incoming.put({'type':'websocket.connect'})
        await incoming.put({'type':'websocket.receive','bytes':b'\x00\xffpython'})
        async def send(value):
            sent.append(value)
            if value.get('bytes')==b'\x00\xffpython': echoed.set()
        task=asyncio.create_task(self.module.proxy_application(self.scope(path,ws=True),incoming.get,send))
        await asyncio.wait_for(echoed.wait(),3)
        self.current.side_effect=ValueError('revoked')
        await asyncio.wait_for(task,3)
        self.assertEqual(sent[0]['type'],'websocket.accept')
        self.assertEqual(sent[-1]['type'],'websocket.close')
        self.assertEqual(sent[-1]['code'],4403)
