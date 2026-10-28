"""Database-backed, pull-based work protocol for GPU host agents."""

import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from rentals.models import Rental

from .models import GPUHost


class JobConflict(Exception):
    """The report is stale, belongs to another host, or repeats a changed job."""


def record_heartbeat(host):
    now = timezone.now()
    GPUHost.objects.filter(pk=host.pk).update(
        connection_status=GPUHost.ConnectionStatus.ONLINE,
        last_heartbeat_at=now,
    )


def host_is_available(host, now=None):
    now = now or timezone.now()
    return (
        host.sharing_enabled
        and host.connection_status == GPUHost.ConnectionStatus.ONLINE
        and host.last_heartbeat_at is not None
        and host.last_heartbeat_at >= now - timedelta(seconds=settings.GPU_AGENT_HEARTBEAT_SECONDS)
    )


def claim_next_job(host_id, *, frameworks=None, allow_unavailable_stops=False):
    """Claim one job under a short transaction; never reissue a start job."""
    with transaction.atomic():
        host = GPUHost.objects.get(pk=host_id)
        now = timezone.now()
        available = host_is_available(host, now)
        if not available and not allow_unavailable_stops:
            return None

        stale_stop = now - timedelta(seconds=settings.GPU_AGENT_CLAIM_SECONDS)
        jobs = Rental.objects.select_for_update().filter(assigned_gpu__host_id=host_id)
        if frameworks is None:
            jobs = jobs.exclude(framework='jupyter_cpu')
        else:
            jobs = jobs.filter(framework__in=frameworks)
        rental = jobs.filter(status=Rental.Status.STOPPING).filter(
            Q(agent_claim_id__isnull=True) | Q(agent_claimed_at__lt=stale_stop)
        ).order_by("pk").first()
        operation = "stop"
        if rental is None and available:
            rental = jobs.filter(
                status=Rental.Status.STARTING, agent_claim_id__isnull=True
            ).order_by("created_at", "pk").first()
            operation = "start"
        if rental is None:
            return None

        rental.agent_claim_id = uuid.uuid4()
        rental.agent_claimed_at = now
        rental.save(update_fields=["agent_claim_id", "agent_claimed_at"])
        return {
            "rental_id": rental.pk,
            "claim_id": str(rental.agent_claim_id),
            "operation": operation,
            "framework": rental.framework,
            "gpu_index": rental.assigned_gpu.gpu_index,
            "container_id": rental.container_id,
        }


def report_job(host_id, data):
    """Apply a result only to the currently claimed job on this host."""
    try:
        rental_id = int(data["rental_id"])
        claim_id = uuid.UUID(str(data["claim_id"]))
        operation = data["operation"]
        success = data["success"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid job report") from exc
    if type(success) is not bool or operation not in ("start", "stop"):
        raise ValueError("Invalid job report")

    with transaction.atomic():
        rental = Rental.objects.select_for_update().filter(
            pk=rental_id, assigned_gpu__host_id=host_id
        ).first()
        if rental is None or rental.agent_claim_id != claim_id:
            raise JobConflict("Unknown or stale claim")
        if operation == "start" and rental.status in (Rental.Status.READY, Rental.Status.FAILED):
            return rental  # A successful report may be repeated after a lost HTTP reply.
        if operation == "stop" and rental.status in (Rental.Status.ENDED, Rental.Status.FAILED):
            return rental
        expected = Rental.Status.STARTING if operation == "start" else Rental.Status.STOPPING
        if rental.status != expected:
            raise JobConflict("Job state changed")

        now = timezone.now()
        if operation == "start":
            if success:
                container_id = data.get("container_id")
                mode = data.get("runtime_mode")
                if (
                    data.get("healthy") is not True
                    or not isinstance(container_id, str)
                    or not (1 <= len(container_id) <= 128)
                    or mode not in (("fake", "docker") if settings.GPU_ENABLE_DOCKER_REPORTS else ("fake",))
                ):
                    raise ValueError("A start needs a permitted runtime and a healthy container")
                rental.container_id = container_id
                rental.runtime_mode = mode
                rental.started_at = now
                rental.expires_at = now + timedelta(minutes=rental.duration_minutes)
                rental.status = Rental.Status.READY
                rental.last_error = ""
            else:
                rental.last_error = str(data.get("error", "Container start failed"))[:2000]
                if data.get("stopped") is True:
                    rental.status = Rental.Status.FAILED
                    rental.ended_at = now
                else:
                    rental.status = Rental.Status.STOPPING
                    rental.agent_claim_id = None
                    rental.agent_claimed_at = None
                    container_id = data.get("container_id")
                    if isinstance(container_id, str) and len(container_id) <= 128:
                        rental.container_id = container_id
        elif success:
            rental.status = Rental.Status.FAILED if rental.started_at is None else Rental.Status.ENDED
            rental.ended_at = now
        else:
            rental.last_error = str(data.get("error", "Container stop failed"))[:2000]
            rental.agent_claim_id = None
            rental.agent_claimed_at = None
        rental.save()
        return rental
