"""Bounded Host-only Jupyter v1 binary protocol, not part of readiness policy.

Format: https://github.com/jupyter-server/jupyter_server/blob/main/docs/source/developers/websocket-protocols.rst
"""
import json
import struct

PROTOCOL='v1.kernel.websocket.jupyter.org'
LIMIT=8*1024*1024
PARTS=('header','parent_header','metadata','content')
CHANNELS={'shell','iopub','stdin','control','hb'}


def encode_v1(message):
    if message.get('channel') not in CHANNELS:
        raise ValueError('Unknown kernel channel')
    buffers=message.get('buffers',[])
    if not isinstance(buffers,(list,tuple)) or len(buffers)>32:
        raise ValueError('Kernel buffer budget exceeded')
    pieces=[message['channel'].encode()]
    for key in PARTS:
        if not isinstance(message.get(key),dict): raise ValueError('Invalid kernel JSON part')
        pieces.append(json.dumps(message[key],ensure_ascii=False,separators=(',',':')).encode())
    if any(not isinstance(b,(bytes,bytearray,memoryview)) for b in buffers):
        raise ValueError('Invalid kernel binary buffer')
    pieces.extend(bytes(b) for b in buffers)
    count=len(pieces)+1
    offsets=[8*(count+1)]
    for piece in pieces: offsets.append(offsets[-1]+len(piece))
    if offsets[-1]>LIMIT: raise ValueError('Kernel frame budget exceeded')
    return struct.pack('<Q',count)+struct.pack('<'+'Q'*count,*offsets)+b''.join(pieces)


def decode_v1(raw):
    if not isinstance(raw,bytes) or not 56<=len(raw)<=LIMIT:
        raise ValueError('Invalid kernel binary frame length')
    count=struct.unpack_from('<Q',raw)[0]
    if not 6<=count<=38 or 8*(count+1)>len(raw):
        raise ValueError('Invalid kernel offset count')
    offsets=struct.unpack_from('<'+'Q'*count,raw,8)
    if (offsets[0]!=8*(count+1) or offsets[-1]!=len(raw)
            or any(a>b for a,b in zip(offsets,offsets[1:]))):
        raise ValueError('Invalid kernel offsets')
    pieces=[raw[a:b] for a,b in zip(offsets,offsets[1:])]
    try:
        result={'channel':pieces[0].decode('utf-8')}
        if result['channel'] not in CHANNELS: raise ValueError('Unknown kernel channel')
        for key,piece in zip(PARTS,pieces[1:5]):
            value=json.loads(piece)
            if not isinstance(value,dict): raise ValueError('Invalid kernel JSON part')
            result[key]=value
        result['buffers']=pieces[5:]
        return result
    except (UnicodeError,RecursionError,json.JSONDecodeError) as exc:
        raise ValueError('Invalid kernel JSON encoding') from exc
