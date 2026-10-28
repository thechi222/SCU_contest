"""Host-separated TLS router. Notebook origins never enter Django platform URLs."""
import asyncio
import os
import re
import secrets
import time
from asgiref.sync import sync_to_async
from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.jupyter_settings')
django_application=get_asgi_application()
from django.conf import settings
from notebooks.proxy import proxy_application,reply,headers_for


async def maintenance():
    from notebooks.maintenance import tick
    while True:
        try: await sync_to_async(tick,thread_sensitive=True)()
        except Exception: pass  # No raw request/secret/exception enters logs.
        await asyncio.sleep(2)


async def application(scope,receive,send):
    if scope['type']=='lifespan':
        task=None
        while True:
            event=await receive()
            if event['type']=='lifespan.startup':
                task=asyncio.create_task(maintenance())
                await send({'type':'lifespan.startup.complete'})
            elif event['type']=='lifespan.shutdown':
                if task:
                    task.cancel(); await asyncio.gather(task,return_exceptions=True)
                await send({'type':'lifespan.shutdown.complete'}); return
        return
    try:
        headers=headers_for(scope)
        host=headers.get('host','')
        if scope.get('scheme') not in {'https','wss'}: raise ValueError('TLS required')
        if re.fullmatch(r'[a-f0-9]{32}\.nb\.localhost:'+str(settings.JUPYTER_PUBLIC_PORT),host):
            return await proxy_application(scope,receive,send)
        if scope['type']!='http' or host!=f'127.0.0.1:{settings.JUPYTER_PUBLIC_PORT}':
            raise ValueError('Unknown platform host')
        # Gate large uploads before Django's request spooling, with bounded time/bytes.
        path=scope.get('path','')
        upload=re.fullmatch(r'/notebooks/agent/hosts/([1-9][0-9]*)/checkpoint/[a-f0-9]{32}/[1-9][0-9]{0,7}/',path)
        limit=16384
        if upload:
            token=settings.GPU_AGENT_TOKENS.get(upload.group(1),'')
            watchdog=getattr(settings,'GPU_WATCHDOG_TOKENS',{}).get(upload.group(1),'')
            header=headers.get('authorization','')
            if not ((token and secrets.compare_digest(header,'Bearer '+token))
                    or (watchdog and secrets.compare_digest(header,'Bearer '+watchdog))):
                raise ValueError('Upload is not authenticated')
            limit=80*1024*1024
        length=headers.get('content-length')
        if length is not None and (not length.isdecimal() or int(length)>limit):
            return await reply(send,413)
        total=0; exceeded=False; body_complete=False; body_deadline=time.monotonic()+15
        async def limited_receive():
            nonlocal total,exceeded,body_complete
            if body_complete:
                return await receive()  # Disconnect monitoring is not body upload time.
            try:
                event=await asyncio.wait_for(receive(),max(0,body_deadline-time.monotonic()))
            except TimeoutError:
                exceeded=True; return {'type':'http.disconnect'}
            total+=len(event.get('body',b''))
            if total>limit:
                exceeded=True; return {'type':'http.disconnect'}
            if event['type']=='http.request' and not event.get('more_body'):
                body_complete=True
            return event
        await django_application(scope,limited_receive,send)
        if exceeded: await reply(send,413)
    except (ValueError,KeyError,UnicodeError):
        if scope['type']=='websocket': await send({'type':'websocket.close','code':4403})
        else: await reply(send,403)
