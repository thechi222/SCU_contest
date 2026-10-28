"""Image-only real Python kernel, rendered-page secrecy and hard quota test."""
import errno
import importlib.util
import json
from pathlib import Path
import socket
import time
from urllib.request import ProxyHandler, Request, build_opener
from websockets.sync.client import connect


def load(name):
    spec = importlib.util.spec_from_file_location(name,Path(__file__).with_name(name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    record, protocol = load('provision').load_config(), load('kernel_protocol')
    opener = build_opener(ProxyHandler({}))
    headers = {'Host':record['hostname'],'Authorization':'token '+record['token'],
               'Origin':record['origin'],'Content-Type':'application/json'}
    def http(path,method='GET',value=None):
        request = Request('http://127.0.0.1:8888'+path,method=method,headers=headers,
                          data=json.dumps(value).encode() if value is not None else None)
        with opener.open(request,timeout=10) as response:
            raw = response.read(2*1024*1024+1)
            assert len(raw) <= 2*1024*1024
            return raw
    html = http('/lab')
    assert record['token'].encode() not in html
    assert b'jupyter-config-data' in html
    kernel = json.loads(http('/api/kernels','POST',{'name':'python3'}))['id']
    try:
        nonce, request = protocol.probe_request()
        quota = '''
import errno
directory = '/workspace/.quota-' + nonce
os.mkdir(directory, 0o700)
quota_bytes = quota_inodes = False
try:
    try:
        with open(directory + '/bytes', 'xb', buffering=0) as large:
            for _ in range(65):
                large.write(b'0' * 1048576)
    except OSError as failure:
        quota_bytes = failure.errno == errno.ENOSPC
    os.unlink(directory + '/bytes')
    try:
        for number in range(8193):
            with open(directory + '/' + str(number), 'xb'): pass
    except OSError as failure:
        quota_inodes = failure.errno == errno.ENOSPC
finally:
    for name in os.listdir(directory): os.unlink(directory + '/' + name)
    os.rmdir(directory)
assert quota_bytes and quota_inodes, 'Hard workspace quota is not enforced'
'''
        request['content']['code'] = request['content']['code'].replace('print(json.dumps(',quota+'\nprint(json.dumps(')
        collector = protocol.ProofCollector(nonce,request['header']['msg_id'])
        sock = socket.create_connection(('127.0.0.1',8888),timeout=10)
        with connect('ws://'+record['hostname']+':8888/api/kernels/'+kernel+'/channels',
                sock=sock,origin=record['origin'],proxy=None,max_size=65536,
                additional_headers={'Authorization':'token '+record['token']}) as ws:
            ws.send(json.dumps(request))
            deadline = time.monotonic()+30
            while not (collector.reply and collector.idle):
                collector.feed(json.loads(ws.recv(timeout=max(0.1,deadline-time.monotonic()))))
            proof = collector.result()
        print(json.dumps(proof | {'html_token_absent':True,'byte_quota_enospc':True,'inode_quota_enospc':True}))
    finally:
        http('/api/kernels/'+kernel,'DELETE')


if __name__ == '__main__':
    main()
