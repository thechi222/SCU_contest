"""Central periodic scheduling and revocation. Only Agent confirms resource release."""
from django.db import close_old_connections
from django.db.models import F
from django.utils import timezone
from rentals.models import Rental
from rentals.services.scheduler import schedule_queued_rentals
from rentals.services.reaper import mark_expired_rentals
from .models import NotebookRuntime


def tick():
    close_old_connections()
    try:
        now=timezone.now()
        mark_expired_rentals(now)
        stale=NotebookRuntime.objects.filter(rental__status='starting',bootstrap_expires_at__lte=now)
        Rental.objects.filter(pk__in=stale.values('rental_id')).update(status='stopping',
            agent_claim_id=None,agent_claimed_at=None,last_error='BOOTSTRAP_EXPIRED')
        NotebookRuntime.objects.filter(rental__status__in=['stopping','ended','failed'],revoked_at__isnull=True).update(
            revoked_at=now,generation=F('generation')+1)
        return schedule_queued_rentals()
    finally:
        close_old_connections()
