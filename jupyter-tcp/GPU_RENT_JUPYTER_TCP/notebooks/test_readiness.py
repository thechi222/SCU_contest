import importlib
import json
import re
import unittest
from aiohttp import web


SECURITY = {'uid':65532,'gid':65532,'euid':65532,'egid':65532,'Seccomp':2,'NoNewPrivs':1,
            'CapEff':0,'CapPrm':0,'CapBnd':0,'CapAmb':0,'workspace_bytes':67108864,
            'workspace_inodes':8192,'workspace_uid':65532,'workspace_mode':448,
            'no_default_route':True,'egress_denied':True}


class KernelProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mode, self.deleted, self.calls = 'ok', [], []
        async def create(request):
            self.calls.append(dict(request.headers))
            self.assertEqual(await request.json(), {'name':'python3'})
            response = web.json_response({'id':'a' * 8 + '-aaaa-aaaa-aaaa-' + 'a' * 12}, status=201)
            if self.mode == 'compressed':
                response.enable_compression(force=web.ContentCoding.gzip)
            return response
        async def remove(request):
            self.deleted.append(request.match_info['kernel'])
            return web.Response(status=204)
        async def channels(request):
            ws = web.WebSocketResponse(max_msg_size=65536)
            await ws.prepare(request)
            incoming = await ws.receive_json()
            code = incoming['content']['code']
            nonce = re.search(r"nonce = '([a-f0-9]{64})'", code).group(1)
            parent = incoming['header']['msg_id']
            proof = {'nonce':nonce if self.mode != 'wrong_nonce' else 'bad',
                     'file_roundtrip':True,'security':SECURITY}
            messages = [('stream', {'name':'stdout','text':json.dumps(proof)+'\n'}),
                        ('execute_reply',{'status':'error' if self.mode == 'error' else 'ok'}),
                        ('status',{'execution_state':'idle'})]
            for kind, content in messages:
                if self.mode == 'missing_idle' and kind == 'status': continue
                await ws.send_json({'header':{'msg_type':kind},'parent_header':{'msg_id':parent},
                                    'channel':'shell' if kind == 'execute_reply' else 'iopub',
                                    'content':content})
            await ws.close()
            return ws
        app = web.Application()
        app.router.add_post('/api/kernels',create)
        app.router.add_delete('/api/kernels/{kernel}',remove)
        app.router.add_get('/api/kernels/{kernel}/channels',channels)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        site = web.TCPSite(self.runner,'127.0.0.1',0)
        await site.start()
        self.base = 'http://127.0.0.1:' + str(site._server.sockets[0].getsockname()[1])

    async def asyncTearDown(self):
        await self.runner.cleanup()

    async def verify(self):
        module = importlib.import_module('notebooks.readiness')
        self.assertTrue(hasattr(module, 'verify_endpoint'), 'Real HTTP/WS Python verifier is required')
        return await module.verify_endpoint(self.base, 't' * 43, 'https://'+'a'*32+'.nb.localhost:8443')

    async def test_real_http_websocket_requires_execute_nonce_idle_and_deletes_probe_kernel(self):
        proof = await self.verify()
        self.assertTrue(proof['python_executed'])
        self.assertTrue(proof['file_roundtrip'])
        self.assertEqual(len(proof['nonce_sha256']),64)
        self.assertEqual(len(self.deleted),1)
        self.assertEqual(self.calls[0]['Authorization'],'token '+'t'*43)
        self.assertNotIn('Cookie',self.calls[0])

    async def test_wrong_nonce_execute_error_or_missing_idle_never_ready(self):
        for mode in ('wrong_nonce','error','missing_idle'):
            self.mode = mode
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                await self.verify()
        self.assertEqual(len(self.deleted),3)

    async def test_encoded_readiness_response_is_rejected_before_decompression(self):
        self.mode = 'compressed'
        with self.assertRaises(ValueError):
            await self.verify()
