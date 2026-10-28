"""Fixed TCP-only TLS passthrough. No HTTP parsing, TLS key or payload logging."""
import asyncio
import importlib.util
import ipaddress
import os
from pathlib import Path

CHUNK=65536
CLOSE_TIMEOUT=2


async def close_stream(stream):
    try:
        stream.close()
        await asyncio.wait_for(stream.wait_closed(),CLOSE_TIMEOUT)
    except (OSError,TimeoutError):
        stream.transport.abort()
    except asyncio.CancelledError:
        stream.transport.abort()
        raise


def target_from_environment(environment):
    address=ipaddress.ip_address(environment.get('GPU_INGRESS_UPSTREAM',''))
    if address.version!=4 or not any(address in ipaddress.ip_network(net)
            for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('Ingress requires the registered private Web IPv4')
    return str(address)


class Relay:
    def __init__(self,host,port=8443,*,max_connections=32,idle_timeout=120,connect_timeout=3):
        self.host,self.port=host,port
        self.max_connections,self.idle_timeout,self.connect_timeout=max_connections,idle_timeout,connect_timeout
        self.active=0

    async def pump(self,reader,writer,activity):
        while data:=await reader.read(CHUNK):
            activity[0]=asyncio.get_running_loop().time()
            writer.write(data)
            await asyncio.wait_for(writer.drain(),self.idle_timeout)

    async def idle_guard(self,activity):
        while True:
            remaining=self.idle_timeout-(asyncio.get_running_loop().time()-activity[0])
            if remaining<=0: return
            await asyncio.sleep(remaining)

    async def handle(self,reader,writer):
        if self.active>=self.max_connections:
            writer.close(); return
        self.active+=1
        target=None; tasks=[]
        try:
            upstream,target=await asyncio.wait_for(asyncio.open_connection(self.host,self.port,limit=CHUNK),self.connect_timeout)
            activity=[asyncio.get_running_loop().time()]
            tasks=[asyncio.create_task(self.pump(reader,target,activity)),
                   asyncio.create_task(self.pump(upstream,writer,activity)),
                   asyncio.create_task(self.idle_guard(activity))]
            done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
            for task in done: task.result()
        except (OSError,TimeoutError,ConnectionError):
            pass  # No addresses, TLS bytes, request contents or secrets enter logs.
        finally:
            try:
                for task in tasks: task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
                await asyncio.gather(*(close_stream(s) for s in (writer,target) if s is not None),return_exceptions=True)
            finally:
                self.active-=1


async def serve():
    if (os.getuid()!=10001 or importlib.util.find_spec('docker') is not None
            or Path('/var/run/docker.sock').exists() or os.environ.get('DOCKER_HOST')
            or Path('/proc/sys/net/ipv4/ip_forward').read_text().strip()!='0'):
        raise RuntimeError('Ingress isolation is not verified')
    relay=Relay(target_from_environment(os.environ))
    server=await asyncio.start_server(relay.handle,'0.0.0.0',8443,limit=CHUNK,backlog=32)
    async with server: await server.serve_forever()


if __name__=='__main__': asyncio.run(serve())
