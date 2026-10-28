"""Bounded Jupyter message validation shared by Web and image qualification."""
import hashlib
import json
import secrets
import uuid

SECURITY = {'uid':65532,'gid':65532,'euid':65532,'egid':65532,'Seccomp':2,'NoNewPrivs':1,
    'CapEff':0,'CapPrm':0,'CapBnd':0,'CapAmb':0,'workspace_bytes':67108864,
    'workspace_inodes':8192,'workspace_uid':65532,'workspace_mode':448,
    'no_default_route':True,'egress_denied':True}


def probe_request():
    nonce, message_id = secrets.token_hex(32), uuid.uuid4().hex
    code = f"""import importlib.util, json, os
nonce = '{nonce}'
spec = importlib.util.spec_from_file_location('fixed_security', '/opt/runtime/probe.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
path = '/workspace/.platform-probe-' + nonce
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, 'w') as output:
    output.write(nonce)
with open(path) as saved:
    matched = saved.read() == nonce
os.unlink(path)
print(json.dumps({{'nonce':nonce,'file_roundtrip':matched,'security':module.security()}}))
"""
    request = {'header':{'msg_id':message_id,'username':'platform-readiness',
                         'session':uuid.uuid4().hex,'msg_type':'execute_request','version':'5.3'},
        'parent_header':{},'metadata':{},'channel':'shell','buffers':[],
        'content':{'code':code,'silent':False,'store_history':False,'user_expressions':{},
                   'allow_stdin':False,'stop_on_error':True}}
    return nonce, request


class ProofCollector:
    def __init__(self, nonce, message_id):
        self.nonce, self.message_id = nonce, message_id
        self.reply = self.idle = False
        self.output, self.count = '', 0

    def feed(self, value):
        self.count += 1
        if self.count > 100 or not isinstance(value, dict):
            raise ValueError('Invalid kernel message budget')
        if value.get('parent_header',{}).get('msg_id') != self.message_id:
            return
        kind, content = value.get('header',{}).get('msg_type'), value.get('content',{})
        if kind == 'error' or kind == 'execute_reply' and content.get('status') != 'ok':
            raise ValueError('Python execution failed')
        if kind == 'execute_reply' and value.get('channel') == 'shell':
            self.reply = True
        if kind == 'status' and value.get('channel') == 'iopub' and content.get('execution_state') == 'idle':
            self.idle = True
        if kind == 'stream' and content.get('name') == 'stdout':
            self.output += content.get('text','')
            if len(self.output) > 16384:
                raise ValueError('Kernel output budget exceeded')

    def result(self):
        value = json.loads(self.output)
        if (not self.reply or not self.idle or value.get('nonce') != self.nonce
                or value.get('file_roundtrip') is not True
                or any(type(value.get('security',{}).get(k)) is not type(v)
                       or value['security'][k] != v for k,v in SECURITY.items())):
            raise ValueError('Independent Python/security proof is incomplete')
        return {'python_executed':True,'file_roundtrip':True,'security':SECURITY,
                'nonce_sha256':hashlib.sha256(self.nonce.encode()).hexdigest()}
