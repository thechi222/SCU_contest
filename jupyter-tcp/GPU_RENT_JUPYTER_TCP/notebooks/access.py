"""Owner + original Django session + rental lifetime authorize every request."""
from dataclasses import dataclass, field
from datetime import timedelta
import hashlib
import re
import secrets
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone
from .models import GatewaySession, LaunchGrant, NotebookRuntime,HostRuntimePolicy
from .services import secret_for


def digest(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',value):
        raise ValueError('Invalid gateway credential')
    return hashlib.sha256(value.encode()).hexdigest()


def _session(session_key, user):
    session = Session.objects.filter(session_key=session_key,expire_date__gt=timezone.now()).first()
    if session is None or not user.is_active:
        raise ValueError('Platform session has ended')
    values = session.get_decoded()
    if (str(values.get('_auth_user_id')) != str(user.pk)
            or not secrets.compare_digest(values.get('_auth_user_hash',''),user.get_session_auth_hash())):
        raise ValueError('Platform login has changed')
    return session


def _active(runtime):
    rental = runtime.rental
    if (runtime.profile != 'jupyter-cpu-v1' or runtime.namespace != settings.GPU_DOCKER_NAMESPACE
            or rental.framework != 'jupyter_cpu' or rental.runtime_mode != 'jupyter-cpu-v1'
            or rental.status != 'ready' or rental.expires_at is None or rental.expires_at <= timezone.now()
            or runtime.verified_at is None or runtime.revoked_at is not None or not runtime.token_ciphertext):
        raise ValueError('Notebook access is unavailable')
    fresh=timezone.now()-timedelta(seconds=30)
    evidence=runtime.evidence
    if not HostRuntimePolicy.objects.filter(host_id=rental.assigned_gpu.host_id if rental.assigned_gpu_id else None,
            enabled=True,namespace=runtime.namespace,profile=runtime.profile,
            image_id=evidence.get('image_id',''),source_sha256=evidence.get('source_sha256',''),
            watchdog_seen_at__gte=fresh,host__sharing_enabled=True,host__connection_status='online',
            host__last_heartbeat_at__gte=fresh).exists():
        raise ValueError('Runtime host lease/watchdog is no longer fresh')


def runtime_from_host(hostname):
    match = re.fullmatch(r'([a-f0-9]{32})\.nb\.localhost:'+str(settings.JUPYTER_PUBLIC_PORT),hostname)
    if not match:
        raise ValueError('Unknown runtime host')
    return match.group(1)


def issue_launch_grant(user, session_key, runtime_id):
    runtime = NotebookRuntime.objects.select_related('rental').filter(pk=runtime_id,rental__user=user).first()
    if runtime is None:
        raise ValueError('Notebook does not belong to this user')
    _active(runtime)
    session, raw = _session(session_key,user), secrets.token_urlsafe(32)
    LaunchGrant.objects.create(runtime=runtime,user=user,session=session,generation=runtime.generation,
        digest=digest(raw),expires_at=timezone.now()+timedelta(seconds=30))
    return raw


def redeem_grant(raw, hostname):
    runtime_id = runtime_from_host(hostname)
    with transaction.atomic():
        grant = LaunchGrant.objects.select_for_update().select_related('runtime__rental','user').filter(
            digest=digest(raw),runtime_id=runtime_id,consumed_at__isnull=True,expires_at__gt=timezone.now()).first()
        if grant is None:
            raise ValueError('Launch grant expired or already used')
        _active(grant.runtime)
        _session(grant.session_id,grant.user)
        if grant.generation != grant.runtime.generation:
            raise ValueError('Launch grant was revoked')
        # Conditional update also protects SQLite where select_for_update is a no-op.
        if LaunchGrant.objects.filter(pk=grant.pk,consumed_at__isnull=True).update(consumed_at=timezone.now()) != 1:
            raise ValueError('Launch grant already used')
        cookie, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        GatewaySession.objects.create(runtime=grant.runtime,user=grant.user,session_id=grant.session_id,
            generation=grant.generation,digest=digest(cookie),csrf_digest=digest(csrf))
        return cookie, csrf


@dataclass(frozen=True)
class RuntimeAccess:
    runtime_id: str
    upstream: str
    generation: int
    token: str = field(repr=False)
    csrf_digest: str = field(repr=False)
    origin: str = ''


def authorize_runtime(cookie, hostname):
    runtime_id = runtime_from_host(hostname)
    entry = GatewaySession.objects.select_related('runtime__rental','user').filter(
        digest=digest(cookie),runtime_id=runtime_id).first()
    if entry is None:
        raise ValueError('Notebook session is invalid')
    _active(entry.runtime)
    _session(entry.session_id,entry.user)
    if entry.user_id != entry.runtime.rental.user_id or entry.generation != entry.runtime.generation:
        raise ValueError('Notebook entry was revoked')
    return RuntimeAccess(entry.runtime_id.hex,entry.runtime.upstream,entry.generation,
        secret_for(entry.runtime,'token').decode(),entry.csrf_digest,'https://'+hostname)
