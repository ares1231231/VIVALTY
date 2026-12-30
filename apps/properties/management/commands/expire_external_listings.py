"""Archive observed external inventory when its source snapshot becomes stale."""
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.properties.models import Property, Status


class Command(BaseCommand):
    help = "Archive external listings not re-observed within 45 days."

    def handle(self, *args, **options):
        cutoff = timezone.localdate() - timedelta(days=45)
        count = Property.objects.filter(status=Status.ACTIVE, source_observed_on__lt=cutoff).exclude(source_license="").update(status=Status.ARCHIVED)
        self.stdout.write(f"Archived {count} stale external listings.")
