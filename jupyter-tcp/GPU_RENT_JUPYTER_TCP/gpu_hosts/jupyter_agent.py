"""Windows Host Agent. Durable identities precede Docker; ambiguous replies reconcile."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from .agent_worker import _NoRedirect
from .workspace_store import (WorkspaceStore, StorageQuotaExceeded, protected_directory,
                              _not_link, exclusive_lock, runtime_hex)


def timestamp(value):
    result=datetime.fromisoformat(value)
    if result.tzinfo is None: raise ValueError('Lease clock needs timezone')
    return result.timestamp()


class HTTPSAgentTransport:
    def __init__(self,base_url,host_id,key,ca_file,*,watchdog_only=False):
        url=urlsplit(base_url)
        if (url.scheme!='https' or url.hostname!='127.0.0.1' or url.port is None
                or url.username or url.password or url.path or url.query or url.fragment
                or type(host_id) is not int or host_id<1 or not isinstance(key,bytes) or len(key)!=32):
            raise ValueError('Agent requires exact HTTPS loopback origin and private host key')
        self.base,self.host_id,self.key,self.watchdog_only=base_url,host_id,key,watchdog_only
        self.opener=build_opener(ProxyHandler({}),_NoRedirect(),
            HTTPSHandler(context=ssl.create_default_context(cafile=str(ca_file))))

    def _request(self,path,body,headers):
        request=Request(self.base+path,data=body,method='POST',headers={
            'Authorization':'Bearer '+self.key.hex(),**headers})
        try:
            response=self.opener.open(request,timeout=10)
        except HTTPError as exc:
            response=exc
        with response:
            raw=response.read(16385)
            if len(raw)>16384: raise ValueError('Central reply exceeds budget')
            try: value=json.loads(raw) if raw else None
            except (ValueError,UnicodeError): value=None
            return response.code,value

    def post(self,operation,value):
        permitted={'watchdog'} if self.watchdog_only else {'heartbeat','claim','report','lease','reserve','stop-request'}
        if operation not in permitted: raise ValueError('Transport has no authority for this operation')
        raw=json.dumps(value,separators=(',',':'),allow_nan=False).encode()
        if len(raw)>16384: raise ValueError('Agent control record exceeds budget')
        return self._request(f'/notebooks/agent/hosts/{self.host_id}/{operation}/',raw,
                             {'Content-Type':'application/json'})

    def upload(self,runtime_id,sequence,sha256,body,final):
        from .workspace_store import MAX_ARCHIVE
        runtime_hex(runtime_id)
        if (type(sequence) is not int or not 1<=sequence<=99999999
                or not isinstance(body,bytes) or len(body)>MAX_ARCHIVE
                or hashlib.sha256(body).hexdigest()!=sha256):
            raise ValueError('Invalid bounded checkpoint upload')
        return self._request(f'/notebooks/agent/hosts/{self.host_id}/checkpoint/{runtime_id}/{sequence}/',body,
            {'Content-Type':'application/octet-stream','X-Checkpoint-SHA256':sha256,
             'X-Checkpoint-Final':'1' if final else '0'})


def watchdog_fresh(path,namespace):
    try:
        path=Path(path)
        # Liveness observation must not race the worker by creating intermediate
        # directories with inherited ACLs before load_host secures them.
        if not path.parent.is_dir(): return False
        protected_directory(path.parent); _not_link(path)
        if path.stat().st_size>1024: return False
        data=json.loads(path.read_bytes())
        observed=data.get('observed_monotonic')
        return (set(data)=={'format','namespace','pid','observed_monotonic'}
            and data['format']=='gpu-rent-watchdog-v1' and data['namespace']==namespace
            and type(data['pid']) is int and data['pid']>0 and data['pid']!=os.getpid()
            and type(observed) in (int,float) and 0<=time.monotonic()-observed<=10)
    except (ValueError,OSError,TypeError): return False


def deadline_elapsed(record):
    now=time.monotonic()
    return (now<record.get('clock_anchor',now) or now>=record.get('deadline_monotonic',0)
            or time.time()>=record.get('deadline_wall',0))


def retry_final_upload(transport,journal,root,runtime,*,max_attempts=None):
    with journal.lock(): record=journal.read(runtime)
    last=record.get('pending_final_sequence')
    if last is None: return
    key=base64.urlsafe_b64decode(record['workspace_key']+'=')
    store=WorkspaceStore(root,key,journal.namespace)
    for attempt,sequence in enumerate(range(min(record.get('uploaded_sequence',0)+1,last),last+1)):
        if max_attempts is not None and attempt>=max_attempts: break
        store.read(runtime,sequence)
        raw=(store._directory(runtime)/f'{sequence:08d}.gcm').read_bytes()
        code,_=transport.upload(runtime,sequence,hashlib.sha256(raw).hexdigest(),raw,sequence==last)
        if code!=200: raise OSError('Final checkpoint upload was not confirmed')
        with journal.lock():
            current=journal.read(runtime); current['uploaded_sequence']=sequence
            if sequence==last and current.get('pending_final_sequence')==last:
                current['pending_final_sequence']=None; current['final_uploaded_sequence']=last
                current['checkpoint_error']=''
            journal.write(runtime,current)


class JupyterAgent:
    def __init__(self,transport,executor,journal,checkpoint_root,watchdog_stamp):
        self.transport,self.executor,self.journal=transport,executor,journal
        self.root=protected_directory(Path(checkpoint_root))
        self.stamp=Path(watchdog_stamp)
        if journal.namespace!=executor.namespace: raise ValueError('Agent installation identities differ')

    def _read(self,runtime):
        with self.journal.lock(): return self.journal.read(runtime)

    def _update(self,runtime,**values):
        with self.journal.lock():
            record=self.journal.read(runtime)
            if record is None: raise ValueError('Missing durable runtime identity')
            record.update(values); self.journal.write(runtime,record)
            return record

    def _store(self,record):
        key=base64.urlsafe_b64decode(record['workspace_key']+'=')
        return WorkspaceStore(self.root,key,self.executor.namespace)

    def poll(self):
        with exclusive_lock(self.journal.root / '.worker-lock'):
            self.reconcile()
            status,_=self.transport.post('heartbeat',{})
            if status!=200: return 'central_unavailable'
            fresh=watchdog_fresh(self.stamp,self.executor.namespace)
            code,job=self.transport.post('claim',{'stop_only':True} if not fresh else {})
            if code==204: return None if fresh else 'watchdog_unavailable'
            if code!=200 or not isinstance(job,dict): return 'central_unavailable'
            runtime=runtime_hex(job['runtime_id'])
            if (job.get('namespace')!=self.executor.namespace or job.get('profile')!='jupyter-cpu-v1'
                    or job.get('framework')!='jupyter_cpu' or type(job.get('rental_id')) is not int
                    or job['rental_id']<1 or job.get('operation') not in {'start','stop'}):
                raise ValueError('Invalid fixed runtime job')
            if job['operation']=='stop':
                record=self._read(runtime)
                if record is None:
                    raise ValueError('Stop requires durable local identity; reconcile manually')
                self._update(runtime,claim_id=job['claim_id'],stop_job=True,phase='stopping')
                self.stop(runtime)
                return 'stop'
            if not fresh: return 'watchdog_unavailable'
            if self._read(runtime) is not None:
                return 'reconcile'  # Never recreate or reprovision a journaled runtime.
            remaining=min(120,timestamp(job['bootstrap_expires_at'])-time.time())
            if remaining<=0: return 'bootstrap_expired'
            now=time.monotonic()
            record=dict(job,token=secrets.token_urlsafe(32),workspace_key=secrets.token_urlsafe(32),
                phase='creating',container_id='',stopped=False,deadline_monotonic=now+remaining,
                deadline_wall=time.time()+remaining,clock_anchor=now,last_checkpoint_monotonic=now)
            with self.journal.lock(): self.journal.write(runtime,record)
            try:
                self._store(record).reserve_runtime(runtime)
                code,_=self.transport.post('reserve',{'runtime_id':runtime,'workspace_key':record['workspace_key']})
                if code!=200: raise ValueError('Workspace reservation failed')
                with exclusive_lock(self.journal.root/(runtime+'.operation-lock')):
                    current=self._read(runtime)
                    if current.get('stopped') or deadline_elapsed(current):
                        raise ValueError('Bootstrap lease has already ended')
                    state=self.executor.start_runtime(rental_id=job['rental_id'],runtime_id=runtime,
                        token=record['token'],hostname=runtime+'.nb.localhost',
                        deadline=time.time()+min(14400,int(job['duration_minutes'])*60)+120)
                    self._update(runtime,container_id=state.container_id,evidence=state.evidence,phase='report_pending')
                self._report_start(runtime)
            except Exception as exc:
                if self._read(runtime)['phase']=='report_pending':
                    return 'start'  # Ambiguous successful report is resolved by lease.
                cid=getattr(exc,'container_id','')
                if isinstance(cid,str) and re.fullmatch(r'[a-f0-9]{64}',cid):
                    self._update(runtime,container_id=cid)
                self.stop(runtime,error='START_FAILED')
            return 'start'

    def _report_start(self,runtime):
        record=self._read(runtime)
        report={k:record[k] for k in ('rental_id','claim_id','runtime_id','challenge','container_id','token','workspace_key','evidence')}
        report.update(operation='start',success=True,healthy=True,runtime_mode='jupyter-cpu-v1')
        code,value=self.transport.post('report',report)
        if code==200 and isinstance(value,dict) and value.get('status')=='ready':
            self._ready_deadline(runtime,value)
        elif 400<=code<500:
            self.stop(runtime,error='REPORT_REJECTED')

    def _ready_deadline(self,runtime,lease):
        with exclusive_lock(self.journal.root/(runtime+'.operation-lock')):
            with self.journal.lock():
                record=self.journal.read(runtime)
                if record.get('stopped') or record['phase'] in {'stopping','stopped_pending','finished'} or deadline_elapsed(record):
                    raise ValueError('A late ready acknowledgement cannot renew a stopped/expired runtime')
                remaining=max(0,timestamp(lease['expires_at'])-timestamp(lease['server_now']))
                remaining=min(remaining,int(record['duration_minutes'])*60)
                end=time.monotonic()+remaining; wall=time.time()+remaining
                if record.get('ready_committed'):
                    end=min(end,record['deadline_monotonic']); wall=min(wall,record['deadline_wall'])
                record.update(phase='ready',ready_committed=True,deadline_monotonic=end,deadline_wall=wall)
                self.journal.write(runtime,record)

    def reconcile(self):
        with self.journal.lock(): identities=self.journal.identities()
        for runtime in identities:
            record=self._read(runtime)
            if record.get('phase')=='finished': continue
            if deadline_elapsed(record):
                self.stop(runtime,error='LEASE_EXPIRED'); continue
            try:
                code,value=self.transport.post('lease',{'runtime_ids':[runtime]})
                if code!=200: continue
                leases=value.get('leases',[])
                if len(leases)!=1: self.stop(runtime,error='RECONCILIATION_REQUIRED'); continue
                lease=leases[0]
                if (lease.get('runtime_id')!=runtime or lease.get('rental_id')!=record['rental_id']
                        or lease.get('namespace')!=record['namespace']
                        or lease.get('claim_id')!=record['claim_id']):
                    self.stop(runtime,error='RECONCILIATION_REQUIRED'); continue
                if lease['status'] in {'ended','failed'}:
                    if not record.get('stopped'): self.stop(runtime,error='LEASE_EXPIRED')
                    else: self._update(runtime,phase='finished')
                    continue
                if lease['status']=='stopping' or record['phase'] in {'stopping','stopped_pending'}:
                    self.stop(runtime,error=record.get('error','LEASE_EXPIRED')); continue
                if not record.get('container_id'):
                    container=self.executor._lookup(record['rental_id'])
                    if container is not None:
                        self.executor._check_runtime(record['rental_id'],runtime,container)
                        record=self._update(runtime,container_id=container.id,phase='report_pending')
                    else:
                        self.stop(runtime,error='START_FAILED'); continue
                if lease['status']=='ready':
                    if lease.get('container_id')!=record['container_id']:
                        self.stop(runtime,error='RECONCILIATION_REQUIRED'); continue
                    self._ready_deadline(runtime,lease)
                elif lease['status']=='starting':
                    try:
                        evidence=self.executor.security_evidence(record['rental_id'],runtime,record['container_id'])
                        self._update(runtime,evidence=evidence,phase='report_pending')
                        self._report_start(runtime)
                    except Exception: self.stop(runtime,error='START_FAILED')
                current=self._read(runtime)
                if current['phase']=='ready' and time.monotonic()-current['last_checkpoint_monotonic']>=60:
                    try: self.checkpoint(runtime)
                    except StorageQuotaExceeded: self.stop(runtime,error='QUOTA_EXCEEDED')
                    except Exception: self.stop(runtime,error='SNAPSHOT_FAILED')
            except (OSError,ValueError,TypeError,KeyError):
                # Central loss never renews a local deadline.
                continue
        # All local lifecycle checks precede bounded retained-upload retry work.
        for runtime in identities:
            record=self._read(runtime)
            if record.get('pending_final_sequence') is not None and record.get('stopped'):
                try: retry_final_upload(self.transport,self.journal,self.root,runtime,max_attempts=1)
                except Exception: pass
                break

    def checkpoint(self,runtime,final=False):
        with exclusive_lock(self.journal.root/(runtime+'.operation-lock')):
            store,saved=self._save_checkpoint(runtime,final)
        self._upload_checkpoint(runtime,store,saved,final)
        return saved

    def _save_checkpoint(self,runtime,final):
        record=self._read(runtime)
        store=self._store(record)
        container=self.executor._lookup(record['rental_id'],record['container_id'])
        if container is None: raise ValueError('Stopped/absent runtime cannot be snapshotted')
        self.executor._check_runtime(record['rental_id'],runtime,container)
        container.reload()
        if container.attrs.get('State',{}).get('Running') is not True:
            raise ValueError('Workspace is no longer live')
        paused=False
        try:
            container.pause(); paused=True
            chunks,_=container.get_archive('/workspace',chunk_size=4*1024*1024)
            saved=store.checkpoint(runtime,chunks,final=final)
        finally:
            if paused: container.unpause()
        if final: self._update(runtime,pending_final_sequence=saved.sequence)
        return store,saved

    def _upload_checkpoint(self,runtime,store,saved,final):
        if final:
            retry_final_upload(self.transport,self.journal,self.root,runtime)
            self._update(runtime,last_checkpoint_monotonic=time.monotonic())
            return
        record=self._read(runtime)
        # Finalization is idempotent even when unchanged bytes were already saved centrally.
        first=record.get('uploaded_sequence',0)+1
        if final: first=min(first,saved.sequence)
        for sequence in range(first,saved.sequence+1):
            path=store._directory(runtime)/f'{sequence:08d}.gcm'
            raw=path.read_bytes()
            code,_=self.transport.upload(runtime,sequence,hashlib.sha256(raw).hexdigest(),raw,final and sequence==saved.sequence)
            if code!=200:
                if code==507: raise StorageQuotaExceeded('Central retained budget is exhausted')
                raise OSError('Checkpoint upload was not acknowledged')
            self._update(runtime,uploaded_sequence=sequence)
        self._update(runtime,last_checkpoint_monotonic=time.monotonic())

    def stop(self,runtime,error='LEASE_EXPIRED'):
        record=self._read(runtime)
        if not record.get('stop_job'):
            try:
                code,value=self.transport.post('stop-request',{'runtime_id':runtime,'error':error})
                if code==200 and value.get('status')=='stopping':
                    record=self._update(runtime,claim_id=value['claim_id'],stop_job=True)
            except (OSError,ValueError): pass
        saved=None
        with exclusive_lock(self.journal.root/(runtime+'.operation-lock')):
            record=self._update(runtime,phase='stopping',error=error)
            if not record.get('stopped'):
                try:
                    if record.get('container_id'): saved=self._save_checkpoint(runtime,True)
                except Exception: error='SNAPSHOT_FAILED'
                try:
                    self.executor.stop_runtime(record['rental_id'],runtime,record.get('container_id',''))
                    self._update(runtime,stopped=True,phase='stopped_pending',error=error)
                except Exception:
                    self._update(runtime,stopped=False,phase='stopping',error='STOP_FAILED')
        # Network loss cannot delay physical stop; local encrypted bytes remain retained.
        if saved is not None:
            try: self._upload_checkpoint(runtime,*saved,True)
            except Exception: self._update(runtime,checkpoint_error='SNAPSHOT_FAILED')
        record=self._read(runtime)
        report={'rental_id':record['rental_id'],'claim_id':record['claim_id'],
            'runtime_id':runtime,'operation':'stop' if record.get('stop_job') else 'start',
            'success':record.get('stopped') is True if record.get('stop_job') else False,
            'stopped':record.get('stopped') is True,'container_id':record.get('container_id',''),
            'error':record.get('error',error)}
        try:
            code,value=self.transport.post('report',report)
            if code==200 and isinstance(value,dict) and value.get('status') in {'failed','ended'}:
                self._update(runtime,phase='finished')
        except (OSError,ValueError): pass
        return record.get('stopped') is True
