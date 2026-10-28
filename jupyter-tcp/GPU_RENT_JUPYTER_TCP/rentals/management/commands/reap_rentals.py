from django.core.management.base import BaseCommand

from rentals.services.reaper import mark_expired_rentals


class Command(BaseCommand):
    help = "Mark expired ready rentals for remote stop; does not release GPUs yet."

    def handle(self, *args, **options):
        count = mark_expired_rentals()
        self.stdout.write(f"Requested stop for {count} rental(s).")
