"""Dry-run a sample or sync the approved, private partner feed."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from datetime import timedelta

import requests
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.properties.models import PropertyListListing, PropertyListSync
from apps.properties.services.propertylist_feed import parse_snapshot, _url

MAX_BYTES = 100 * 1024 * 1024


class Command(BaseCommand):
    help = "Validate a PropertyList sample, or fetch approved Spain sale inventory."

    def add_arguments(self, parser):
        parser.add_argument("--sample", type=Path, help="Local synthetic fixture; dry-run only.")
        parser.add_argument("--apply", action="store_true", help="Requires approved portal and live feed.")
        parser.add_argument("--purge-stale", action="store_true", help="Remove data after seven days without sync.")

    def handle(self, *args, **opts):
        if opts["purge_stale"]:
            if opts["sample"] or opts["apply"]:
                raise CommandError("Use --purge-stale alone.")
            with transaction.atomic():
                state = PropertyListSync.objects.select_for_update().filter(key="spain").first()
                if not state or not state.fetched_at or state.fetched_at <= timezone.now() - timedelta(days=7):
                    PropertyListListing.objects.all().delete()
            return
        if opts["sample"] and opts["apply"]:
            raise CommandError("Synthetic samples cannot be published.")
        url = os.getenv("PROPERTYLIST_FEED_URL", "")
        tag = os.getenv("PROPERTYLIST_PORTAL_TAG", "")
        if not opts["sample"] and (not url or not tag):
            raise CommandError("Approved portal feed URL and tag must be configured.")
        if opts["apply"] and os.getenv("PROPERTYLIST_APPROVED") != "1":
            raise CommandError("Confirm partner portal approval before applying.")
        try:
            if opts["sample"]:
                if opts["sample"].stat().st_size > MAX_BYTES:
                    raise ValueError("Oversized sample")
                payload = json.loads(opts["sample"].read_bytes())
            else:
                _url(url, provider=True)
                if "/feed-format/samples/" in urlsplit(url).path:
                    raise ValueError("Synthetic sample address is not a live feed")
                # Never emit URL/credential-bearing request errors.
                with requests.get(url, timeout=(10, 90), stream=True, allow_redirects=False) as response:
                    if response.status_code != 200:
                        raise ValueError("Feed request failed")
                    raw = bytearray()
                    for chunk in response.iter_content(65536):
                        raw.extend(chunk)
                        if len(raw) > MAX_BYTES:
                            raise ValueError("Oversized feed")
                payload = json.loads(raw)
            generated, received_tag, rows = parse_snapshot(payload, expected_tag=tag if not opts["sample"] else None)
        except (ValueError, TypeError, KeyError, AttributeError, OSError, requests.RequestException):
            raise CommandError("Invalid or unavailable PropertyList snapshot; existing data unchanged.") from None
        if not opts["apply"]:
            self.stdout.write(f"Dry run: {len(rows)} Spanish sale listings validated; nothing saved.")
            return
        with transaction.atomic():
            state, _ = PropertyListSync.objects.select_for_update().get_or_create(key="spain")
            if state.portal_tag and state.portal_tag != received_tag:
                raise CommandError("Portal tag changed; operator review required.")
            if state.generated_at and generated < state.generated_at:
                raise CommandError("Refusing an older snapshot.")
            fields = [field.name for field in PropertyListListing._meta.concrete_fields if not field.primary_key]
            PropertyListListing.objects.bulk_create(rows, batch_size=250, update_conflicts=True,
                                                    update_fields=fields, unique_fields=["listing_id"])
            ids = {row.listing_id for row in rows}
            missing = [pk for pk in PropertyListListing.objects.values_list("pk", flat=True).iterator() if pk not in ids]
            for offset in range(0, len(missing), 500):
                PropertyListListing.objects.filter(pk__in=missing[offset:offset + 500]).delete()
            state.fetched_at = timezone.now()
            state.generated_at = generated
            state.portal_tag = received_tag
            state.save()
        self.stdout.write(f"Applied: {len(rows)} Spanish sale listings; {len(missing)} withdrawn listings removed.")
