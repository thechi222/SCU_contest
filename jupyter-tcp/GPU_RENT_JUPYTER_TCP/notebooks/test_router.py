import importlib
import importlib.util
import unittest
import asyncio
from django.apps import apps
from unittest import skipUnless
from unittest.mock import AsyncMock,patch
from django.test import SimpleTestCase
from django.urls import Resolver404, resolve


@skipUnless(apps.is_installed('notebooks'),'Opt-in settings required')
class DedicatedURLTests(SimpleTestCase):
    def test_platform_does_not_register_admin_or_legacy_agent(self):
        for path in ('/admin/', '/admin/login/', '/agent/hosts/1/heartbeat/',
                     '/agent/hosts/1/claim/', '/agent/hosts/1/report/'):
            with self.subTest(path=path), self.assertRaises(Resolver404):
                resolve(path)

    def test_required_browser_and_machine_routes_are_retained(self):
        expected = {'/accounts/login/':'login', '/accounts/logout/':'logout',
                    '/rentals/':'rentals:create',
                    '/notebooks/agent/hosts/1/heartbeat/':'notebooks:agent',
                    '/notebooks/rentals/1/launch/':'notebooks:launch'}
        for path, name in expected.items():
            with self.subTest(path=path):
                self.assertEqual(resolve(path).view_name, name)

    def test_machine_api_requires_bearer_even_on_loopback(self):
        for path in ('/notebooks/agent/hosts/1/heartbeat/',
                     '/notebooks/agent/hosts/1/claim/',
                     '/notebooks/agent/hosts/1/watchdog/'):
            with self.subTest(path=path):
                response=self.client.post(path, data='{}',content_type='application/json',
                                          secure=True, HTTP_HOST='127.0.0.1:8443')
                self.assertEqual(response.status_code,403)


@skipUnless(apps.is_installed('notebooks'),'Opt-in settings required')
class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_body_timeout_does_not_cancel_a_completed_body_during_slow_readiness(self):
        module=importlib.import_module('config.jupyter_asgi')
        queue=asyncio.Queue()
        await queue.put({'type':'http.request','body':b'{}','more_body':False})
        sent=[]
        async def send(value): sent.append(value)
        async def slow_django(scope,receive,send):
            await receive()
            disconnect=asyncio.create_task(receive())
            try:
                await asyncio.sleep(0.1)
                await send({'type':'http.response.start','status':499 if disconnect.done() else 200,'headers':[]})
                await send({'type':'http.response.body','body':b''})
            finally:
                disconnect.cancel(); await asyncio.gather(disconnect,return_exceptions=True)
        # Scale the external timeout clock without waiting15seconds in each test.
        real_wait=asyncio.wait_for
        async def short_wait(awaitable,timeout): return await real_wait(awaitable,0.02)
        with (patch.object(module,'django_application',slow_django),
              patch.object(module.asyncio,'wait_for',short_wait)):
            await module.application({'type':'http','scheme':'https','path':'/notebooks/agent/hosts/1/report/',
                'headers':[(b'host',b'127.0.0.1:8443')]},queue.get,send)
        self.assertEqual(sent[0]['status'],200)
    async def test_runtime_origin_cannot_reach_platform_or_agent_routes(self):
        self.assertIsNotNone(importlib.util.find_spec('config.jupyter_asgi'))
        module=importlib.import_module('config.jupyter_asgi')
        with (patch.object(module,'proxy_application',new_callable=AsyncMock) as proxy,
              patch.object(module,'django_application',new_callable=AsyncMock) as django):
            scope={'type':'http','scheme':'https','path':'/admin/','raw_path':b'/admin/',
                'query_string':b'','headers':[(b'host',b'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.nb.localhost:8443')]}
            await module.application(scope,AsyncMock(),AsyncMock())
            proxy.assert_awaited_once(); django.assert_not_awaited()

    async def test_unrecognized_host_or_plain_http_cannot_reach_django(self):
        self.assertIsNotNone(importlib.util.find_spec('config.jupyter_asgi'))
        module=importlib.import_module('config.jupyter_asgi')
        with patch.object(module,'django_application',new_callable=AsyncMock) as django:
            for host,scheme in [(b'evil.nb.localhost:8443','https'),(b'127.0.0.1:8443','http')]:
                sent=[]
                async def send(value): sent.append(value)
                await module.application({'type':'http','scheme':scheme,'path':'/',
                    'headers':[(b'host',host)]},AsyncMock(),send)
                self.assertEqual(sent[0]['status'],403)
            django.assert_not_awaited()
