"""Request cleanup for expired rentals without assuming remote stop succeeded."""

from django.utils import timezone

from rentals.models import Rental


def mark_expired_rentals(now=None):
    """Move expired ready rentals to stopping; return affected row count."""
    now = now or timezone.now()
    return Rental.objects.filter(
        status=Rental.Status.READY, expires_at__lte=now
    ).update(
        status=Rental.Status.STOPPING,
        agent_claim_id=None,
        agent_claimed_at=None,
    )
