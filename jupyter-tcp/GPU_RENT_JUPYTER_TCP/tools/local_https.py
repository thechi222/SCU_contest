"""Host-only E2E transport: literal loopback routing, original TLS SNI/Host/CA."""
from http.client import HTTPSConnection
import re
import socket
from urllib.request import HTTPSHandler
from aiohttp.abc import AbstractResolver


def loopback_address(host):
    if host!='127.0.0.1' and not re.fullmatch(r'[a-f0-9]{32}\.nb\.localhost',host):
        raise ValueError('The local E2E client cannot resolve external hosts')
    return '127.0.0.1'


def connect_loopback(address,timeout=socket._GLOBAL_DEFAULT_TIMEOUT,source_address=None):
    return socket.create_connection((loopback_address(address[0]),address[1]),timeout,source_address)


class LoopbackHTTPSConnection(HTTPSConnection):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        # HTTPSConnection still wraps with server_hostname=self.host, so a
        # UUID.nb.localhost certificate mismatch fails the normal verifier.
        self._create_connection=connect_loopback


class LoopbackHTTPSHandler(HTTPSHandler):
    def https_open(self,request):
        return self.do_open(LoopbackHTTPSConnection,request,context=self._context)


class LocalhostResolver(AbstractResolver):
    async def resolve(self,host,port=0,family=socket.AF_INET):
        return [{'hostname':host,'host':loopback_address(host),'port':port,'family':socket.AF_INET,
                 'proto':socket.IPPROTO_TCP,'flags':socket.AI_NUMERICHOST}]

    async def close(self):
        pass
