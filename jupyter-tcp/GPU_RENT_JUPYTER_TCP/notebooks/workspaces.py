"""Bounded encrypted checkpoint intake; downloads remain owner authorized after expiry."""
import base64
import hashlib
import re
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from gpu_hosts.services import JobConflict
from gpu_hosts.workspace_store import WorkspaceStore, seal, unseal
from .models import NotebookRuntime, CheckpointRecord
from .services import _aad, secret_for


def store_for(runtime):
    return WorkspaceStore(settings.JUPYTER_WORKSPACE_ROOT,secret_for(runtime,'workspace'),runtime.namespace)


def reserve_workspace(host_id,data):
    value = data.get('workspace_key')
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',value):
        raise ValueError('Invalid workspace key')
    key = base64.urlsafe_b64decode(value+'=')
    with transaction.atomic():
        runtime = NotebookRuntime.objects.select_for_update().select_related('rental').filter(
            pk=data.get('runtime_id'),rental__assigned_gpu__host_id=host_id).first()
        if runtime is None or runtime.rental.status not in {'starting','ready'}:
            raise JobConflict('Runtime cannot reserve workspace')
        if runtime.workspace_key_ciphertext:
            if secret_for(runtime,'workspace') != key:
                raise JobConflict('Workspace key cannot rotate')
        else:
            runtime.workspace_key_ciphertext = seal(settings.JUPYTER_MASTER_KEY,key,_aad(runtime,'workspace'))
            runtime.save(update_fields=['workspace_key_ciphertext'])
        store_for(runtime).reserve_runtime(runtime.pk.hex)


def receive_checkpoint(host_id,runtime_id,sequence,expected_hash,chunks,final=False):
    if type(sequence) is not int or not 1 <= sequence <= 99999999 or not re.fullmatch(r'[a-f0-9]{64}',expected_hash):
        raise ValueError('Invalid checkpoint identity')
    runtime = NotebookRuntime.objects.select_related('rental').filter(pk=runtime_id,
        rental__assigned_gpu__host_id=host_id).first()
    if runtime is None or not runtime.workspace_key_ciphertext:
        raise JobConflict('Workspace was not reserved on this host')
    # Same store lock serializes sequence validation, data publication and DB receipt.
    from gpu_hosts.workspace_store import exclusive_lock, MAX_ARCHIVE
    store = store_for(runtime)
    with exclusive_lock(store.root / '.upload-lock'):
        raw = bytearray()
        for chunk in chunks:
            if not isinstance(chunk,bytes) or len(chunk)>4*1024*1024 or len(raw)+len(chunk)>MAX_ARCHIVE:
                raise ValueError('Checkpoint exceeds intake budget')
            raw.extend(chunk)
        if hashlib.sha256(raw).hexdigest()!=expected_hash:
            raise ValueError('Checkpoint digest differs')
        old = CheckpointRecord.objects.filter(runtime=runtime,sequence=sequence).first()
        if old is not None:
            if old.sha256 != expected_hash:
                raise JobConflict('Checkpoint sequence is immutable')
            if final:
                plain=store.read(runtime.pk.hex,old.storage_sequence)
                store.checkpoint(runtime.pk.hex,(plain[i:i+4*1024*1024]
                    for i in range(0,len(plain),4*1024*1024)),final=True)
            return old
        last = runtime.checkpoints.order_by('-sequence').first()
        if sequence != (last.sequence+1 if last else 1):
            raise JobConflict('Checkpoint sequence must increase without gaps')
        plain = unseal(store.key,bytes(raw),store._aad(runtime.pk.hex,sequence))
        saved = store.checkpoint(runtime.pk.hex,(plain[i:i+4*1024*1024]
            for i in range(0,len(plain),4*1024*1024)),final=final)
        receipt = CheckpointRecord.objects.create(runtime=runtime,sequence=sequence,
            storage_sequence=saved.sequence,sha256=expected_hash,size=len(raw))
        NotebookRuntime.objects.filter(pk=runtime.pk).update(last_checkpoint_at=timezone.now(),last_checkpoint_error='')
        return receipt
