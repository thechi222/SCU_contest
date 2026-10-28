"""Narrow Jupyter gate. No Docker import and no broad Docker-ready switch."""
from dataclasses import dataclass, field
import base64
from datetime import timedelta
import ipaddress
import math
import re
import time
import uuid

from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from gpu_hosts.jupyter_profile import PROFILE, FRAMEWORK, load_profile
from gpu_hosts.services import JobConflict, claim_next_job, report_job
from gpu_hosts.workspace_store import seal, unseal
from rentals.models import Rental
from .models import HostRuntimePolicy, NotebookRuntime
from .readiness import verify_python_kernel

REQUIRED_SECURITY = {
    'uid':65532, 'gid':65532, 'euid':65532, 'egid':65532, 'Seccomp':2, 'NoNewPrivs':1,
    'CapEff':0, 'CapPrm':0, 'CapBnd':0, 'CapAmb':0,
    'workspace_bytes':67108864, 'workspace_inodes':8192,
    'workspace_uid':65532, 'workspace_mode':448,
    'no_default_route':True, 'egress_denied':True,
}


def _security_ok(value):
    return isinstance(value, dict) and all(type(value.get(k)) is type(v) and value[k] == v
                                           for k, v in REQUIRED_SECURITY.items())


def policy_for(host_id, *, now=None):
    now = now or timezone.now()
    policy = HostRuntimePolicy.objects.filter(host_id=host_id, enabled=True, profile=PROFILE,
        namespace=settings.GPU_DOCKER_NAMESPACE,
        watchdog_seen_at__gte=now-timedelta(seconds=30)).first()
    if policy is None:
        raise ValueError('Jupyter host policy or independent watchdog is unavailable')
    manifest = load_profile()
    if (manifest['image_id'] != policy.image_id or manifest['source_sha256'] != policy.source_sha256):
        raise ValueError('Host image differs from approved immutable profile')
    return policy


def _identity(data):
    try:
        rental_id, claim_id = data['rental_id'], uuid.UUID(str(data['claim_id']))
        if type(rental_id) is not int or rental_id <= 0:
            raise ValueError('Invalid rental')
        return rental_id, claim_id
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError('Invalid runtime claim') from exc


def claim_jupyter_job(host_id,*,stop_only=False):
    with transaction.atomic():
        # Stop is permitted even after sharing/profile/watchdog has been disabled.
        stopping = Rental.objects.filter(assigned_gpu__host_id=host_id,
            framework=FRAMEWORK, status=Rental.Status.STOPPING).exists()
        if not stopping:
            if stop_only: return None
            try:
                policy_for(host_id)
            except ValueError:
                return None
        job = claim_next_job(host_id, frameworks=(FRAMEWORK,), allow_unavailable_stops=True)
        if job is None:
            return None
        rental = Rental.objects.get(pk=job['rental_id'])
        runtime, _ = NotebookRuntime.objects.get_or_create(rental=rental, defaults={
            'namespace': settings.GPU_DOCKER_NAMESPACE,
            'bootstrap_expires_at': timezone.now() + timedelta(seconds=120),
        })
        return job | {'runtime_id':runtime.pk.hex, 'profile':PROFILE, 'namespace':runtime.namespace,
                      'challenge':runtime.challenge, 'duration_minutes':rental.duration_minutes,
                      'bootstrap_expires_at':runtime.bootstrap_expires_at.isoformat()}


def request_stop(host_id,data):
    allowed={'QUOTA_EXCEEDED','SNAPSHOT_FAILED','LEASE_EXPIRED','START_FAILED',
             'STOP_FAILED','REPORT_REJECTED','RECONCILIATION_REQUIRED'}
    error=data.get('error') if data.get('error') in allowed else 'RUNTIME_OPERATION_FAILED'
    with transaction.atomic():
        runtime=NotebookRuntime.objects.select_for_update().select_related('rental').filter(
            pk=data.get('runtime_id'),rental__assigned_gpu__host_id=host_id).first()
        if runtime is None: raise JobConflict('Unknown runtime')
        rental=Rental.objects.select_for_update().get(pk=runtime.rental_id)
        if rental.status in {'ended','failed'}: return {'status':rental.status}
        if rental.status not in {'ready','starting','stopping'}: raise JobConflict('Runtime cannot stop')
        if rental.status!='stopping' or rental.agent_claim_id is None:
            rental.agent_claim_id=uuid.uuid4(); rental.agent_claimed_at=timezone.now()
        rental.status='stopping'; rental.last_error=error; rental.save()
        if runtime.revoked_at is None:
            runtime.revoked_at=timezone.now(); runtime.generation+=1; runtime.save()
        return {'status':'stopping','claim_id':str(rental.agent_claim_id)}


def _aad(runtime, kind):
    return f'central-v1:{kind}:{runtime.namespace}:{runtime.pk.hex}:{runtime.rental_id}'.encode()


def secret_for(runtime, kind):
    value = runtime.token_ciphertext if kind == 'token' else runtime.workspace_key_ciphertext
    return unseal(settings.JUPYTER_MASTER_KEY, bytes(value), _aad(runtime, kind))


@dataclass(frozen=True)
class PreparedRuntime:
    rental_id: int
    host_id: int
    claim_id: uuid.UUID
    runtime_id: uuid.UUID
    container_id: str
    upstream: str
    network_id: str
    evidence: dict
    proof: dict
    token_ciphertext: bytes = field(repr=False)
    workspace_key_ciphertext: bytes = field(repr=False)
    checked_at: float = 0


def prepare_ready(host_id, data):
    rental_id, claim_id = _identity(data)
    policy = policy_for(host_id)
    runtime = NotebookRuntime.objects.select_related('rental').filter(
        rental_id=rental_id, rental__assigned_gpu__host_id=host_id).first()
    if runtime is None or runtime.rental.agent_claim_id != claim_id:
        raise JobConflict('Unknown or stale runtime claim')
    rental = runtime.rental
    if rental.status == Rental.Status.READY:
        if (data.get('runtime_id') == runtime.pk.hex and data.get('container_id') == runtime.container_id
                and data.get('challenge') == runtime.challenge and runtime.verified_at is not None):
            return rental  # A lost response must not re-probe or reset billing.
        raise JobConflict('Runtime identity changed')
    if rental.status != Rental.Status.STARTING or runtime.revoked_at is not None:
        raise JobConflict('Runtime state changed')
    if (data.get('runtime_mode') != PROFILE or data.get('healthy') is not True
            or data.get('runtime_id') != runtime.pk.hex or data.get('challenge') != runtime.challenge
            or runtime.namespace != policy.namespace or runtime.bootstrap_expires_at <= timezone.now()
            or not isinstance(data.get('container_id'), str)
            or not re.fullmatch(r'[a-f0-9]{64}', data['container_id'])
            or not isinstance(data.get('token'), str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', data['token'])):
        raise ValueError('Runtime identity or private provisioning data is invalid')
    try:
        key_text = data['workspace_key']
        if not isinstance(key_text, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', key_text):
            raise ValueError('Invalid workspace key')
        workspace_key = base64.urlsafe_b64decode(key_text + '=')
        if len(workspace_key) != 32:
            raise ValueError('Invalid workspace key')
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError('Private workspace key is required') from exc
    evidence = data.get('evidence')
    if not isinstance(evidence, dict) or any(evidence.get(k) != v for k, v in {
        'profile':PROFILE, 'runtime_id':runtime.pk.hex, 'container_id':data['container_id'],
        'namespace':policy.namespace, 'image_id':policy.image_id, 'source_sha256':policy.source_sha256,
    }.items()):
        raise ValueError('Runtime image evidence differs from approved policy')
    observed = evidence.get('observed_at')
    if (type(observed) not in (int, float) or not math.isfinite(observed)
            or not -5 <= time.time() - observed <= 30 or not _security_ok(evidence.get('security'))
            or not isinstance(evidence.get('network_id'), str)
            or not re.fullmatch(r'[a-f0-9]{64}', evidence['network_id'])):
        raise ValueError('Runtime security evidence is stale or incomplete')
    try:
        address = ipaddress.ip_address(evidence.get('upstream', ''))
        if address.version != 4 or not any(address in ipaddress.ip_network(net)
                for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
            raise ValueError('Invalid private endpoint')
    except (TypeError, ValueError) as exc:
        raise ValueError('Runtime must use a private attested IPv4 endpoint') from exc
    # A short reservation stops concurrent reports spawning duplicate probe kernels.
    with transaction.atomic():
        current = NotebookRuntime.objects.select_for_update().select_related('rental').get(pk=runtime.pk)
        if current.rental.agent_claim_id != claim_id or current.rental.status != Rental.Status.STARTING:
            raise JobConflict('Runtime state changed before verification')
        if current.verification_started_at is not None:
            raise JobConflict('Runtime verification is already reserved; reconcile the lease')
        current.verification_started_at = timezone.now()
        current.save(update_fields=['verification_started_at'])
    origin = f'https://{runtime.pk.hex}.nb.localhost:{settings.JUPYTER_PUBLIC_PORT}'
    try:
        proof = async_to_sync(verify_python_kernel)(str(address), data['token'], origin)
    except Exception as exc:
        raise ValueError('Independent Python readiness failed') from exc
    if (not isinstance(proof, dict) or proof.get('python_executed') is not True
            or proof.get('file_roundtrip') is not True or not _security_ok(proof.get('security'))
            or not re.fullmatch(r'[a-f0-9]{64}', str(proof.get('nonce_sha256', '')))):
        raise ValueError('Independent Python readiness proof is incomplete')
    return PreparedRuntime(rental_id, host_id, claim_id, runtime.pk, data['container_id'],
        str(address), evidence['network_id'], evidence, proof,
        seal(settings.JUPYTER_MASTER_KEY, data['token'].encode(), _aad(runtime, 'token')),
        seal(settings.JUPYTER_MASTER_KEY, workspace_key, _aad(runtime, 'workspace')), time.monotonic())


def commit_ready(prepared):
    if isinstance(prepared, Rental):
        return prepared
    if time.monotonic() - prepared.checked_at > 30:
        raise ValueError('Readiness proof expired before commit')
    with transaction.atomic():
        rental = Rental.objects.select_for_update().get(pk=prepared.rental_id,
            assigned_gpu__host_id=prepared.host_id)
        runtime = NotebookRuntime.objects.select_for_update().get(pk=prepared.runtime_id, rental=rental)
        policy_for(prepared.host_id)
        if (rental.agent_claim_id != prepared.claim_id or rental.status != Rental.Status.STARTING
                or runtime.revoked_at is not None or runtime.bootstrap_expires_at <= timezone.now()):
            raise JobConflict('Rental changed while readiness was running')
        now = timezone.now()
        runtime.container_id, runtime.upstream, runtime.network_id = (
            prepared.container_id, prepared.upstream, prepared.network_id)
        runtime.token_ciphertext, runtime.workspace_key_ciphertext = prepared.token_ciphertext, prepared.workspace_key_ciphertext
        runtime.verified_at, runtime.evidence, runtime.kernel_proof = now, prepared.evidence, prepared.proof
        runtime.save()
        rental.container_id, rental.runtime_mode = prepared.container_id, PROFILE
        rental.started_at, rental.expires_at = now, now + timedelta(minutes=rental.duration_minutes)
        rental.status, rental.last_error = Rental.Status.READY, ''
        rental.save()
        return rental


def report_runtime(host_id, data):
    if data.get('operation') == 'start' and data.get('success') is True:
        return commit_ready(prepare_ready(host_id, data))
    rental_id, claim_id = _identity(data)
    runtime = NotebookRuntime.objects.filter(rental_id=rental_id,
        rental__assigned_gpu__host_id=host_id).first()
    if runtime is None:
        raise JobConflict('Unknown runtime')
    sanitized = dict(data)
    allowed_errors = {'START_FAILED','STOP_FAILED','SNAPSHOT_FAILED','QUOTA_EXCEEDED',
                      'LEASE_EXPIRED','REPORT_REJECTED','READINESS_FAILED','RECONCILIATION_REQUIRED'}
    if sanitized.get('error') not in allowed_errors:
        sanitized['error'] = 'RUNTIME_OPERATION_FAILED'
    with transaction.atomic():
        rental = report_job(host_id, sanitized)
        if rental.status in (Rental.Status.STOPPING, Rental.Status.FAILED, Rental.Status.ENDED):
            NotebookRuntime.objects.filter(pk=runtime.pk, revoked_at__isnull=True).update(
                revoked_at=timezone.now(), generation=F('generation') + 1)
        return rental


def leases_for(host_id, runtime_ids=None):
    query = NotebookRuntime.objects.select_related('rental').filter(rental__assigned_gpu__host_id=host_id)
    if runtime_ids is not None:
        if not isinstance(runtime_ids, list) or len(runtime_ids) > 64:
            raise ValueError('Invalid lease query')
        try:
            ids = {uuid.UUID(hex=value) for value in runtime_ids}
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError('Invalid lease query') from exc
        query = query.filter(pk__in=ids)
        if query.count() != len(ids):
            raise JobConflict('Lease identities do not belong to this Host')
    else:
        query = query.filter(rental__status__in=['starting', 'ready', 'stopping'])
    return [{'runtime_id':runtime.pk.hex, 'rental_id':runtime.rental_id,
             'claim_id':str(runtime.rental.agent_claim_id) if runtime.rental.agent_claim_id else None,
             'status':runtime.rental.status, 'container_id':runtime.rental.container_id or runtime.container_id,
             'expires_at':runtime.rental.expires_at.isoformat() if runtime.rental.expires_at else None,
             'bootstrap_expires_at':runtime.bootstrap_expires_at.isoformat(),
             'namespace':runtime.namespace, 'server_now':timezone.now().isoformat()}
            for runtime in query]
