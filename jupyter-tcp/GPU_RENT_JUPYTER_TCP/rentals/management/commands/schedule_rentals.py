from django.core.management.base import BaseCommand

from rentals.services.scheduler import schedule_queued_rentals


class Command(BaseCommand):
    help = "Run one finite scheduling pass for queued rentals."

    def handle(self, *args, **options):
        count = schedule_queued_rentals()
        self.stdout.write(f"Assigned {count} rental(s).")
