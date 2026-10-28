"""Protocol requirements of the real HTTP validation client."""
from urllib.parse import parse_qs
import asyncio
from pathlib import Path
import socket
import ssl
import tempfile
import unittest
import struct
import importlib
from unittest.mock import Mock,patch
from tools.run_jupyter_e2e import BrowserHTTP


class BinaryKernelProtocolTests(unittest.TestCase):
    def protocol(self):
        import tools.run_jupyter_e2e as e2e
        self.assertTrue(callable(getattr(e2e,'encode_v1',None)),
                        'Real E2E must support the v1 binary kernel protocol')
        return e2e.encode_v1,e2e.decode_v1

    def test_literal_v1_fixture_preserves_non_utf8_buffers(self):
        encode,decode=self.protocol()
        # Seven offsets, including the end; fixed table length=64 bytes.
        literal=struct.pack('<8Q',7,64,69,71,73,75,77,79)+b'shell'+b'{}'*4+b'\x00\xff'
        message={'channel':'shell','header':{},'parent_header':{},'metadata':{},'content':{},
                 'buffers':[b'\x00\xff']}
        self.assertEqual(decode(literal),message)
        self.assertEqual(encode(message),literal)

    def test_invalid_offsets_and_oversized_binary_frames_are_rejected(self):
        _,decode=self.protocol()
        cases=[b'',struct.pack('<Q',5000),
               struct.pack('<7Q',6,56,55,60,62,64,66)+b'{}'*5,
               struct.pack('<7Q',6,56,61,63,65,67,1000)+b'shell'+b'{}'*4,
               b'x'*(8*1024*1024+1)]
        for value in cases:
            with self.subTest(size=len(value)),self.assertRaises(ValueError): decode(value)


class BrowserFormTests(unittest.TestCase):
    def test_client_resolution_never_accepts_arbitrary_network_targets(self):
        from tools.local_https import loopback_address
        for value in ('example.com','localhost','172.20.0.2','127.0.0.2','a.nb.localhost','a'*32+'.example.com'):
            with self.subTest(value=value),self.assertRaises(ValueError): loopback_address(value)
    def test_anonymous_login_gets_its_own_form_before_posting_csrf(self):
        browser=object.__new__(BrowserHTTP)
        browser.origin='https://127.0.0.1:8443'; cookies={}
        def request(url,method='GET',body=None,headers=None):
            if method=='GET' and url.endswith('/accounts/login/'):
                cookies['__Host-platform-csrf']='c'*32
                return 200,{},b'login form'
            if method=='GET': return 302,{'Location':'/accounts/login/'},b''
            values=parse_qs(body.decode())
            valid=values.get('csrfmiddlewaretoken')==['c'*32] and headers['Origin']==browser.origin
            return (302 if valid else 403),{},b''
        browser.request=request
        browser.cookie=lambda name,host:cookies[name]
        self.assertEqual(browser.form('/accounts/login/',{'username':'student','password':'private'})[0],302)


class LocalHTTPSClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_wrong_san_and_expired_leaf_fail_the_ingress_gate_without_retry(self):
        from datetime import datetime,timedelta,timezone
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
        import ipaddress
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            ca=x509.load_pem_x509_certificate((root/'host-ca/ca.crt').read_bytes())
            signer=serialization.load_pem_private_key((root/'host-ca/ca.key').read_bytes(),password=None)
            key=serialization.load_pem_private_key((root/'secrets/tls/server.key').read_bytes(),password=None)
            async def serve(reader,writer):
                try:
                    await reader.readuntil(b'\r\n\r\n')
                    writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok')
                    await writer.drain()
                except (OSError,asyncio.IncompleteReadError): pass
                finally:
                    writer.close()
                    try: await writer.wait_closed()
                    except OSError: pass
            for reason in ('wrong-san','expired'):
                now=datetime.now(timezone.utc)
                sans=[x509.DNSName('wrong.example')] if reason=='wrong-san' else [x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]
                cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'negative fixture')]))
                    .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
                    .not_valid_before(now-timedelta(days=2)).not_valid_after(now+timedelta(days=1) if reason=='wrong-san' else now-timedelta(days=1))
                    .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
                    .add_extension(x509.SubjectAlternativeName(sans),critical=False)
                    .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
                    .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),critical=False)
                    .add_extension(x509.KeyUsage(True,False,False,False,False,False,False,False,False),critical=True)
                    .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
                    .sign(signer,hashes.SHA256()))
                path=root/(reason+'.crt')
                path.write_bytes(cert.public_bytes(serialization.Encoding.PEM)+ca.public_bytes(serialization.Encoding.PEM))
                context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(path,root/'secrets/tls/server.key')
                server=await asyncio.start_server(serve,'127.0.0.1',0,ssl=context)
                try:
                    data={'origin':'https://127.0.0.1:'+str(server.sockets[0].getsockname()[1]),'namespace':'test-only'}
                    with (patch.object(deploy,'preflight'),patch.object(deploy,'registered_executor',return_value=Mock()),
                          patch.object(deploy,'load_prepared',return_value=data),
                          patch.object(deploy,'probe_https',wraps=deploy.probe_https) as probe):
                        with self.subTest(reason=reason),self.assertRaises(ssl.SSLCertVerificationError):
                            await asyncio.to_thread(deploy.verify_ingress,Mock(),root,timeout=1)
                        self.assertEqual(probe.call_count,1)
                    self.assertEqual(list(root.glob('ingress-verification-*.json')),[])
                finally:
                    server.close();await server.wait_closed()

    async def test_ingress_probe_requires_the_prepared_ca_and_rejects_plain_http(self):
        import tools.jupyter_deploy as deploy
        from tools.prepare_jupyter import prepare
        self.assertTrue(callable(getattr(deploy,'probe_https',None)),
                        'Ingress verification needs an actual strictly verified HTTPS probe')
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            other=Path(prepare(Path(temporary)/'runs')['directory'])
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(root/'secrets/tls/server.crt',root/'secrets/tls/server.key')
            async def serve(reader,writer):
                await reader.readuntil(b'\r\n\r\n')
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok')
                await writer.drain();writer.close()
                try: await writer.wait_closed()
                except OSError: pass
            server=await asyncio.start_server(serve,'127.0.0.1',0,ssl=context)
            try:
                origin='https://127.0.0.1:'+str(server.sockets[0].getsockname()[1])
                self.assertEqual(await asyncio.to_thread(deploy.probe_https,origin,root/'host-ca/ca.crt'),200)
                with self.assertRaises(ssl.SSLCertVerificationError):
                    await asyncio.to_thread(deploy.probe_https,origin,other/'host-ca/ca.crt')
                with self.assertRaises(ValueError):
                    await asyncio.to_thread(deploy.probe_https,origin.replace('https:','http:'),root/'host-ca/ca.crt')
            finally:
                server.close(); await server.wait_closed()

    async def test_localhost_alias_uses_loopback_with_original_sni_and_verified_ca(self):
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(root/'secrets/tls/server.crt',root/'secrets/tls/server.key')
            host='a'*32+'.nb.localhost'; names=[]; requests=[]
            context.set_servername_callback(lambda connection,name,ctx:names.append(name))
            async def serve(reader,writer):
                requests.append(await reader.readuntil(b'\r\n\r\n'))
                writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok')
                await writer.drain(); writer.close()
                try: await writer.wait_closed()
                except OSError: pass  # urllib may close TCP without TLS close_notify on Windows.
            server=await asyncio.start_server(serve,'127.0.0.1',0,ssl=context)
            try:
                port=server.sockets[0].getsockname()[1]
                browser=BrowserHTTP(f'https://127.0.0.1:{port}',root/'host-ca/ca.crt')
                lookup=socket.getaddrinfo
                def local_only(address,*args,**kwargs):
                    if address!='127.0.0.1': raise socket.gaierror('Simulated Windows localhost alias DNS absence')
                    return lookup(address,*args,**kwargs)
                with patch.object(socket,'getaddrinfo',local_only):
                    status,_,body=await asyncio.to_thread(browser.request,f'https://{host}:{port}/lab')
                self.assertEqual((status,body),(200,b'ok'))
                self.assertEqual(names,[host])
                self.assertIn(f'Host: {host}:{port}'.encode(),requests[0])
            finally:
                server.close(); await server.wait_closed()
