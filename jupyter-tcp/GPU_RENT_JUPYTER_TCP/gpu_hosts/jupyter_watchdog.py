"""Separate process: stops expired owned runtimes, never creates or extends one."""
import json
import os
import time
import threading
import base64
import hashlib
from pathlib import Path
from .jupyter_agent import deadline_elapsed,retry_final_upload
from .workspace_store import write_private, protected_directory,exclusive_lock,StoreBusy,WorkspaceStore


class Watchdog:
    def __init__(self,executor,journal,stamp,transport,*,checkpoint_root=None):
        self.executor,self.journal,self.stamp,self.transport=executor,journal,stamp,transport
        if executor.namespace!=journal.namespace: raise ValueError('Watchdog namespace differs')
        protected_directory(stamp.parent)
        self.checkpoint_root=protected_directory(Path(checkpoint_root)) if checkpoint_root is not None else None
        self.network_worker=None

    def final_checkpoint(self,runtime,record,container):
        if self.checkpoint_root is None: return None
        key=base64.urlsafe_b64decode(record['workspace_key']+'=')
        store=WorkspaceStore(self.checkpoint_root,key,self.journal.namespace)
        container.reload()
        if container.attrs.get('State',{}).get('Running') is not True: return None
        paused=False
        try:
            container.pause(); paused=True
            chunks,_=container.get_archive('/workspace',chunk_size=4*1024*1024)
            saved=store.checkpoint(runtime,chunks,final=True)
            with self.journal.lock():
                current=self.journal.read(runtime); current['pending_final_sequence']=saved.sequence
                self.journal.write(runtime,current)
            return store,saved
        finally:
            if paused: container.unpause()

    def enforce_deadlines(self):
        stopped=0
        with self.journal.lock(): identities=self.journal.identities()
        for runtime in identities:
            saved=None
            try:
                with exclusive_lock(self.journal.root/(runtime+'.operation-lock')):
                    with self.journal.lock(): record=self.journal.read(runtime)
                    if record.get('stopped') or not deadline_elapsed(record): continue
                    try:
                        container=self.executor._lookup(record['rental_id'],record.get('container_id',''))
                        if container is not None:
                            self.executor._check_runtime(record['rental_id'],runtime,container)
                            record['container_id']=container.id
                            try: saved=self.final_checkpoint(runtime,record,container)
                            except Exception: record['checkpoint_error']='SNAPSHOT_FAILED'
                        self.executor.stop_runtime(record['rental_id'],runtime,record.get('container_id',''))
                        record.update(stopped=True,phase='stopped_pending',error='LEASE_EXPIRED')
                        stopped+=1
                    except Exception:
                        record.update(stopped=False,phase='stopping',error='STOP_FAILED')
                    with self.journal.lock():
                        latest=self.journal.read(runtime)
                        for key in ('container_id','stopped','phase','error','checkpoint_error'):
                            if key in record: latest[key]=record[key]
                        self.journal.write(runtime,latest)
            except StoreBusy:
                continue
        return stopped

    def network_tick(self):
        # A separate Journal instance uses the same OS lock, with thread-local state.
        from .jupyter_journal import Journal
        journal=Journal(self.journal.root,self.journal.key,self.journal.namespace)
        try:
            code,_=self.transport.post('watchdog',{})
            if code!=200 or self.checkpoint_root is None: return
            with journal.lock(): identities=journal.identities()
            for runtime in identities:
                with journal.lock(): record=journal.read(runtime)
                if record.get('stopped') and record.get('pending_final_sequence') is not None:
                    retry_final_upload(self.transport,journal,self.checkpoint_root,runtime,max_attempts=1)
                    break
        except Exception:
            pass  # Retained bytes remain pending for the next network pass.

    def tick(self):
        count=self.enforce_deadlines()
        write_private(self.stamp,json.dumps({'format':'gpu-rent-watchdog-v1','namespace':self.journal.namespace,
            'pid':os.getpid(),'observed_monotonic':time.monotonic()}).encode(),replace=True)
        if self.network_worker is None or not self.network_worker.is_alive():
            self.network_worker=threading.Thread(target=self.network_tick,daemon=True,name='jupyter-watchdog-network')
            self.network_worker.start()
        return count
