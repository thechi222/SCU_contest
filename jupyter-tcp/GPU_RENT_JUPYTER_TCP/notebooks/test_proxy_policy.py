import importlib
import importlib.util
import unittest


class ProxyPolicyTests(unittest.TestCase):
    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('notebooks.proxy_policy'), 'Proxy requires narrow paths and credential stripping')
        return importlib.import_module('notebooks.proxy_policy')

    def test_fixed_notebook_routes_and_binary_channels_are_supported(self):
        module = self.module()
        for method,path,query,websocket in [('GET',b'/lab',b'',False),
                ('GET',b'/static/lab/main.js',b'v=abc',False),
                ('PUT',b'/api/contents/lesson.ipynb',b'',False),
                ('POST',b'/api/kernels',b'',False),
                ('GET',b'/api/kernels/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/channels',b'session_id=abc',True)]:
            self.assertTrue(module.valid_route(method,path,query,websocket=websocket))

    def test_ssrf_encoded_traversal_extension_install_and_token_queries_are_rejected(self):
        module = self.module()
        for path,query in [(b'//169.254.169.254/',b''),(b'/api/contents/%2e%2e/secrets',b''),
                (b'/api/contents/%252e%252e',b''),(b'/api/contents/a%2fb',b''),
                (b'/lab/api/extensions',b''),(b'/api/terminals',b''),(b'/api/shutdown',b''),
                (b'/api/kernels',b'token=secret'),(b'/api/kernels',b'url=http://evil'),
                (b'/api/kernels',b'session_id=a&session_id=b')]:
            with self.subTest(path=path,query=query):
                self.assertFalse(module.valid_route('POST',path,query))

    def test_browser_credentials_and_forwarding_headers_never_go_upstream(self):
        module = self.module()
        headers = module.upstream_headers({'cookie':'platform=secret','authorization':'Bearer bad',
            'x-forwarded-host':'evil','host':'evil','accept':'application/json'},'private-token',
            'https://'+'a'*32+'.nb.localhost:8443')
        self.assertEqual(headers['Authorization'],'token private-token')
        self.assertNotIn('Cookie',headers)
        self.assertNotIn('x-forwarded-host',headers)
        self.assertEqual(headers['Host'],'a'*32+'.nb.localhost:8443')
