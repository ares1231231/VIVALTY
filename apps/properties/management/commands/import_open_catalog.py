"""Normalize explicitly open-licensed sale listings, without photos or invented claims.

Only license terms allowing public, commercial redistribution of listing data are
accepted. This command reads a local, reviewed snapshot, never scrapes a portal.
"""
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from django.core.management.base import BaseCommand, CommandError
from django.core.validators import URLValidator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.geo.models import City, Country
from apps.properties.models import Property, PropertyType, Status
from apps.users.models import User

LICENSES = {"CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/"}
OWNER = "external-catalog@vivalty.invalid"
VALIDATE_URL = URLValidator(schemes=["https"])


def url(value):
    VALIDATE_URL(value)
    if len(value) > 1000 or urlsplit(value).username or urlsplit(value).password:
        raise ValueError("Invalid public URL")
    return value


def string(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value)>limit:
        raise ValueError("Invalid text field")
    return value.strip()


class Command(BaseCommand):
    help = "Import an explicitly authorized open-license sale listing snapshot (dry run by default)."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--authorized", action="store_true")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--archive-missing", action="store_true", help="Only use for a complete provider snapshot.")

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts["apply"] and not opts["authorized"]:
            raise CommandError("Confirm commercial redistribution rights with --authorized.")
        today = timezone.localdate()
        cutoff = today - timedelta(days=45)
        try:
            if opts["file"].stat().st_size > 25000000:
                raise ValueError("File too large")
            data = json.loads(opts["file"].read_text(encoding="utf-8"))
            provider = string(data["source"], 200)
            license_name = data["license"]
            if LICENSES.get(license_name) != data["license_url"]:
                raise ValueError("Unsupported open license")
            terms = url(data["terms_url"])
            rows = data["listings"]
            if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
                raise ValueError("Expected 1–10000 rows")
            normalized = []
            seen = set()
            source_prefix = "OPEN-" + hashlib.sha256(provider.casefold().encode()).hexdigest()[:12] + "-"
            for row in rows:
                source_url = url(row["source_url"])
                ref = source_prefix + hashlib.sha256(source_url.encode()).hexdigest()[:32]
                if ref in seen:
                    raise ValueError("Duplicate source URL")
                seen.add(ref)
                observed = date.fromisoformat(row["source_observed_on"])
                added = date.fromisoformat(row["source_added_on"]) if row.get("source_added_on") else None
                if observed > today or (added and added > observed):
                    raise ValueError("Invalid observation/publication dates")
                if observed < cutoff:
                    continue
                code = string(row["country_code"], 2).upper()
                cur = string(row["currency"], 3).upper()
                if len(code) != 2 or not code.isalpha() or len(cur)!=3 or not cur.isalpha():
                    raise ValueError("Expected ISO country and currency codes")
                kind = row["property_type"]
                if kind not in PropertyType.values:
                    raise ValueError("Unsupported property type")
                price, area = Decimal(str(row["price"])), Decimal(str(row["area_sqm"]))
                if not (0 < price <= Decimal("999999999999.99") and 0 < area <= Decimal("999999.99")):
                    raise ValueError("Invalid price or area")
                for key in ("bedrooms", "bathrooms"):
                    v = row.get(key)
                    if v is not None and (type(v) is not int or not 0 <= v <= 100):
                        raise ValueError("Invalid room count")
                normalized.append((ref, code, string(row["country_name"],100), string(row["city"],120), cur, {
                    "title":string(row["title"],200),
                    "description":"Asking price and specifications reported by the original provider. Consult the source for photos, full details and current availability.",
                    "price":price, "area_sqm":area,"property_type":kind,"currency":cur,
                    "bedrooms":row.get("bedrooms"),"bathrooms":row.get("bathrooms"),
                    "listing_agency":provider,"source_license":license_name,"source_license_url":data["license_url"],
                    "source_terms_url":terms,"source_url":source_url,"source_observed_on":observed,"source_added_on":added,
                    "source_updated_at":timezone.now(),"is_verified":False,"is_featured":False,"is_premium":False,
                }))
        except (OSError, ValueError, TypeError, KeyError, ValidationError, InvalidOperation) as exc:
            raise CommandError(f"Invalid open catalogue: {exc}") from exc

        if not opts["apply"]:
            self.stdout.write(f"Dry run: {len(normalized)} current licensed listings, {len(rows)-len(normalized)} stale.")
            return
        if not normalized:
            self.stdout.write("No current listings in snapshot; no changes made.")
            return
        owner, _ = User.objects.get_or_create(email=OWNER, defaults={
            "username":OWNER,"password":"!","role":"owner","is_active":False,"company_name":"Vivalty external catalogue",
        })
        if owner.is_active or owner.is_staff or owner.is_superuser:
            raise CommandError("External catalogue account must be inactive.")
        created = updated = 0
        for ref, code, country_name, city_name, currency, fields in sorted(normalized,key=lambda row:row[5]["source_added_on"] or date.min):
            country, _ = Country.objects.get_or_create(code=code, defaults={
                "name":country_name,"currency":currency,"flag_emoji":"".join(chr(0x1F1E6+ord(c)-65) for c in code),
            })
            if country.currency != currency:
                raise CommandError(f"Currency mismatch for {code}")
            city, _ = City.objects.get_or_create(country=country, slug=slugify(city_name), defaults={"name":city_name})
            prop = Property.objects.select_for_update().filter(owner=owner, listing_ref=ref).first()
            if prop is None:
                Property.objects.create(owner=owner, listing_ref=ref, country=country, city=city, status=Status.ACTIVE, **fields)
                created += 1
            elif not prop.source_observed_on or fields["source_observed_on"] > prop.source_observed_on:
                for key,val in fields.items():
                    setattr(prop,key,val)
                prop.country,prop.city = country,city
                # Never silently reverse an operator's manual removal.
                prop.save()
                updated += 1
        archived = 0
        if opts["archive_missing"]:
            archived = Property.objects.filter(owner=owner, listing_ref__startswith=source_prefix, status=Status.ACTIVE).exclude(listing_ref__in=seen).update(status=Status.ARCHIVED)
        self.stdout.write(self.style.SUCCESS(f"Open catalog {provider}: {created} created, {updated} updated, {archived} archived."))
