"""Actual TCP and strictly verified end-to-end TLS, without Docker."""
import asyncio
import importlib.util
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import patch


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path=Path(__file__).resolve().parent.parent/'docker/web/ingress.py'
        self.assertTrue(path.is_file(),'Fixed TCP-only ingress is required')
        spec=importlib.util.spec_from_file_location('ingress_under_test',path)
        self.module=importlib.util.module_from_spec(spec); spec.loader.exec_module(self.module)
        self.servers=[]; self.writers=[]; self.connections=0

    async def asyncTearDown(self):
        for writer in self.writers: writer.close()
        await asyncio.gather(*(w.wait_closed() for w in self.writers),return_exceptions=True)
        for server in self.servers: server.close()
        await asyncio.gather(*(s.wait_closed() for s in self.servers))
        await asyncio.sleep(0.01)

    async def echo(self,reader,writer):
        self.connections+=1; self.writers.append(writer)
        try:
            while data:=await reader.read(65536):
                writer.write(data); await writer.drain()
        finally:
            writer.close()

    async def listen(self,handler,**kwargs):
        server=await asyncio.start_server(handler,'127.0.0.1',0,**kwargs)
        self.servers.append(server)
        return server.sockets[0].getsockname()[1]

    async def relay(self,target,**kwargs):
        relay=self.module.Relay('127.0.0.1',target,**kwargs)
        return relay,await self.listen(relay.handle,limit=65536)

    async def test_binary_bytes_are_forwarded_without_http_or_token_parsing(self):
        relay,port=await self.relay(await self.listen(self.echo))
        reader,writer=await asyncio.open_connection('127.0.0.1',port)
        self.writers.append(writer)
        data=bytes(range(256))*600
        writer.write(data); await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.readexactly(len(data)),3),data)

    async def test_tls_is_verified_end_to_end_with_keys_only_at_backend(self):
        from tools.prepare_jupyter import prepare
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(prepare(Path(temporary)/'runs')['directory'])
            backend=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            backend.load_cert_chain(root/'secrets/tls/server.crt',root/'secrets/tls/server.key')
            client=ssl.create_default_context(cafile=str(root/'host-ca/ca.crt'))
            client.verify_flags|=ssl.VERIFY_X509_STRICT
            relay,port=await self.relay(await self.listen(self.echo,ssl=backend))
            reader,writer=await asyncio.open_connection('127.0.0.1',port,ssl=client,server_hostname='127.0.0.1')
            self.writers.append(writer)
            writer.write(b'end-to-end TLS'); await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.readexactly(14),3),b'end-to-end TLS')
            writer.close(); await writer.wait_closed()

    async def test_connection_budget_rejects_before_opening_another_backend(self):
        relay,port=await self.relay(await self.listen(self.echo),max_connections=1)
        reader,writer=await asyncio.open_connection('127.0.0.1',port); self.writers.append(writer)
        writer.write(b'1'); await writer.drain(); self.assertEqual(await reader.readexactly(1),b'1')
        extra,second=await asyncio.open_connection('127.0.0.1',port); self.writers.append(second)
        self.assertEqual(await asyncio.wait_for(extra.read(1),1),b'')
        self.assertEqual(self.connections,1)

    async def test_idle_connection_closes_and_releases_its_budget(self):
        relay,port=await self.relay(await self.listen(self.echo),idle_timeout=0.05)
        reader,writer=await asyncio.open_connection('127.0.0.1',port); self.writers.append(writer)
        self.assertEqual(await asyncio.wait_for(reader.read(1),1),b'')
        await asyncio.sleep(0.01)
        self.assertEqual(relay.active,0)

    async def test_one_way_active_download_survives_longer_than_the_idle_deadline(self):
        async def download(reader,writer):
            self.writers.append(writer)
            try:
                await reader.readexactly(1)
                for byte in b'abcdefgh':
                    await asyncio.sleep(0.03)
                    writer.write(bytes([byte]));await writer.drain()
            except (OSError,asyncio.IncompleteReadError): pass
            finally: writer.close()
        relay,port=await self.relay(await self.listen(download),idle_timeout=0.12)
        reader,writer=await asyncio.open_connection('127.0.0.1',port)
        self.writers.append(writer)
        writer.write(b'x');await writer.drain()
        received=bytearray()
        async with asyncio.timeout(2):
            while chunk:=await reader.read(100): received.extend(chunk)
        self.assertEqual(bytes(received),b'abcdefgh')

    async def test_production_target_accepts_only_one_literal_private_ipv4(self):
        self.assertEqual(self.module.target_from_environment({'GPU_INGRESS_UPSTREAM':'172.30.0.2'}),'172.30.0.2')
        for value in ('127.0.0.1','8.8.8.8','host.docker.internal','http://172.30.0.2',
                      '172.30.0.2:2375','169.254.169.254','::1',''):
            with self.subTest(value=value),self.assertRaises(ValueError):
                self.module.target_from_environment({'GPU_INGRESS_UPSTREAM':value})

    async def test_stalled_transport_close_cannot_hold_the_connection_budget(self):
        class Reader:
            async def read(self,size): return b''
        class Writer:
            def __init__(self): self.transport=self; self.aborted=False
            def close(self): pass
            async def wait_closed(self): await asyncio.Event().wait()
            def abort(self): self.aborted=True
        client,backend=Writer(),Writer()
        async def connect(*args,**kwargs): return Reader(),backend
        relay=self.module.Relay('127.0.0.1')
        with patch.object(self.module,'CLOSE_TIMEOUT',0.01,create=True), \
                patch.object(self.module.asyncio,'open_connection',connect):
            await asyncio.wait_for(relay.handle(Reader(),client),0.2)
        self.assertEqual(relay.active,0)
        self.assertTrue(client.aborted and backend.aborted)
        class BlockingReader:
            async def read(self,size): await asyncio.Event().wait()
        client,backend=Writer(),Writer()
        async def connect(*args,**kwargs): return BlockingReader(),backend
        with patch.object(self.module,'CLOSE_TIMEOUT',0.01,create=True), \
                patch.object(self.module.asyncio,'open_connection',connect):
            task=asyncio.create_task(relay.handle(BlockingReader(),client))
            await asyncio.sleep(0.01); task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(relay.active,0)
        self.assertTrue(client.aborted and backend.aborted)
