"""Web-owned real HTTP + WebSocket execute verification, without Docker access."""
import asyncio
import ipaddress
import json
import re
from urllib.parse import urlsplit
import aiohttp
from .kernel_protocol import ProofCollector, probe_request


async def verify_python_kernel(upstream, token, origin):
    address = ipaddress.ip_address(upstream)
    if address.version != 4 or not any(address in ipaddress.ip_network(net)
            for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('Private attested IPv4 required')
    return await verify_endpoint(f'http://{address}:8888', token, origin)


async def verify_endpoint(base, token, origin):
    # Only the fixed, attested wrapper above is used by Rental reports.
    host = urlsplit(origin).netloc
    if not re.fullmatch(r'[a-f0-9]{32}\.nb\.localhost:[0-9]{1,5}',host):
        raise ValueError('Invalid runtime origin')
    headers = {'Authorization':'token '+token,'Host':host,'Origin':origin,'Accept-Encoding':'identity'}
    kernel, proof = None, None
    async with aiohttp.ClientSession(headers=headers, trust_env=False,
            cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False,
            timeout=aiohttp.ClientTimeout(total=20)) as client:
        try:
            async with client.post(base+'/api/kernels',json={'name':'python3'},allow_redirects=False) as response:
                if response.headers.get('Content-Encoding','identity') != 'identity':
                    raise ValueError('Encoded readiness responses are not accepted')
                raw = await response.content.read(16385)
                if response.status != 201 or len(raw) > 16384:
                    raise ValueError('Readiness kernel creation failed')
                kernel = json.loads(raw).get('id')
                if not isinstance(kernel,str) or not re.fullmatch(r'[a-f0-9-]{36}',kernel):
                    kernel = None
                    raise ValueError('Invalid readiness kernel identity')
            nonce, request = probe_request()
            collector = ProofCollector(nonce,request['header']['msg_id'])
            async with asyncio.timeout(15):
                async with client.ws_connect(base+f'/api/kernels/{kernel}/channels',
                        max_msg_size=65536,autoping=True) as ws:
                    await ws.send_json(request)
                    async for message in ws:
                        if message.type != aiohttp.WSMsgType.TEXT:
                            raise ValueError('Readiness protocol closed before proof')
                        collector.feed(json.loads(message.data))
                        if collector.reply and collector.idle:
                            proof = collector.result()
                            break
            if proof is None:
                raise ValueError('Python readiness did not finish')
        finally:
            if kernel is not None:
                async with client.delete(base+f'/api/kernels/{kernel}',allow_redirects=False) as response:
                    if response.status != 204:
                        raise ValueError('Readiness kernel cleanup was not confirmed')
    return proof
