"""Short database transactions for assigning queued rentals to available GPUs."""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from gpu_hosts.models import GPUDevice
from rentals.models import Rental

logger = logging.getLogger(__name__)


def find_candidate_gpus(rental):
    """Return allowed GPUs, smallest suitable VRAM first."""
    candidates = GPUDevice.objects.filter(
        vram_gb__gte=rental.min_vram_gb,
        is_enabled=True,
        host__sharing_enabled=True,
        host__connection_status="online",
        host__last_heartbeat_at__gte=timezone.now() - timedelta(
            seconds=settings.GPU_AGENT_HEARTBEAT_SECONDS
        ),
    ).order_by("vram_gb", "id")
    if rental.framework == 'jupyter_cpu':
        if not getattr(settings,'GPU_JUPYTER_ENABLED',False):
            return candidates.none()
        from notebooks.models import HostRuntimePolicy
        from notebooks.services import policy_for
        allowed = []
        for host_id in HostRuntimePolicy.objects.filter(enabled=True).values_list('host_id',flat=True):
            try:
                policy_for(host_id)
                allowed.append(host_id)
            except ValueError:
                continue
        candidates = candidates.filter(host_id__in=allowed)
    return candidates


def allocate_gpu(rental_id):
    """Assign one GPU, or return None if this order cannot be assigned now.

    The partial unique database constraint is the final guard against two
    schedulers choosing the same GPU. Network and container work stay outside
    this transaction.
    """
    try:
        with transaction.atomic():
            rental = Rental.objects.select_for_update().get(pk=rental_id)
            if rental.status != Rental.Status.QUEUED or rental.assigned_gpu_id is not None:
                return None

            occupied = Rental.objects.filter(
                status__in=[Rental.Status.STARTING, Rental.Status.READY, Rental.Status.STOPPING],
                assigned_gpu__isnull=False,
            ).values_list("assigned_gpu_id", flat=True)
            gpu = find_candidate_gpus(rental).exclude(pk__in=occupied).first()
            if gpu is None:
                return None

            rental.assigned_gpu = gpu
            rental.status = Rental.Status.STARTING
            rental.save(update_fields=["assigned_gpu", "status"])
            return gpu
    except (IntegrityError, OperationalError) as exc:
        logger.warning("Allocation deferred for rental %s: %s", rental_id, exc)
        return None


def schedule_queued_rentals():
    """Make one finite pass through the queue; return assignment count."""
    rental_ids = list(Rental.objects.filter(status=Rental.Status.QUEUED).order_by(
        "created_at", "pk"
    ).values_list("pk", flat=True))
    return sum(allocate_gpu(rental_id) is not None for rental_id in rental_ids)
