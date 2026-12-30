"""Import a contractually authorized JSON feed for one existing agency account.

Upload data via a trusted operator/scheduled job. No unauthorized crawling, no
remote requests, no verified badge on first import. Default dry-run.
"""
import json
from pathlib import Path
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.utils import timezone

from apps.geo.models import Country, City
from apps.properties.models import Property, PropertyImage, PropertyType, Status
from apps.users.models import User, Role

URL_CHECK = URLValidator(schemes=["https", "http"])


def required(row, key, max_length):
    val = row.get(key)
    if not isinstance(val, str) or not val.strip() or len(val) > max_length:
        raise ValueError(f"Invalid {key}")
    return val.strip()


def positive_decimal(row, key, maximum):
    try:
        value = Decimal(str(row[key]))
        if not value.is_finite() or not 0 < value <= maximum:
            raise ValueError(f"Invalid {key}")
        return value.quantize(Decimal("0.01"))
    except (KeyError, InvalidOperation):
        raise ValueError(f"Invalid {key}") from None


class Command(BaseCommand):
    help = "Validate/import authorized partner sale listings; new listings require editorial review."

    def add_arguments(self, parser):
        parser.add_argument("file", type=Path)
        parser.add_argument("--agency", required=True, help="Existing agency account email")
        parser.add_argument("--format", choices=["json","kyero"], default="json")
        parser.add_argument("--country", help="ISO country code for an authorized agency XML feed")
        parser.add_argument("--apply", action="store_true", help="Write changes (otherwise validate only)")
        parser.add_argument("--authorized", action="store_true", help="Confirm agency authorized redistribution of data/photos")
        parser.add_argument("--archive-missing", action="store_true", help="Only for a complete snapshot: archive missing partner feed properties")

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts["apply"] and not opts["authorized"]:
            raise CommandError("Confirm written distribution rights with --authorized before applying.")
        owner = User.objects.filter(email__iexact=opts["agency"], role=Role.OWNER, is_active=True, email_verified=True).first()
        if not owner or owner.email in {"demo-owner@vivalty.app", "editorial@vivalty.app", "feeds@vivalty.app"}:
            raise CommandError("An active, email-verified real agency account is required.")
        try:
            if opts["file"].stat().st_size > 25_000_000:
                raise ValueError("File too large")
            if opts["format"] == "kyero":
                from apps.properties.services.kyero_import import parse_kyero
                if not opts["country"]:
                    raise ValueError("--country is required for XML feeds")
                rows = parse_kyero(opts["file"], opts["country"].upper())
            else:
                rows = json.loads(opts["file"].read_text(encoding="utf-8"))
            if not isinstance(rows, list) or not rows or len(rows) > 10000:
                raise ValueError("Expected 1–10000 listing objects")
        except (OSError, ValueError, SyntaxError) as exc:
            raise CommandError(str(exc)) from exc

        seen = set()
        created = updated = 0
        for row in rows:
            try:
                if not isinstance(row, dict):
                    raise ValueError("Each row must be an object")
                ref = required(row, "listing_ref", 52)
                # Namespacing prevents unrelated agencies overwriting one another.
                ref = f"AG{owner.pk}-{ref}"
                if len(ref) > 64 or ref in seen:
                    raise ValueError("Duplicate or excessively long listing_ref")
                seen.add(ref)
                country = Country.objects.get(code__iexact=required(row, "country_code", 2))
                city_slug = required(row, "city_slug", 140)
                city = City.objects.filter(country=country, slug=city_slug).first()
                if city is None:
                    city_name = required(row, "city_name", 120)
                    city = City(country=country, slug=city_slug, name=city_name)
                    if opts["apply"]:
                        city.save()
                kind = required(row, "property_type", 20)
                if kind not in PropertyType.values:
                    raise ValueError("Invalid property type")
                if row.get("transaction") != "sale":
                    raise ValueError("Only sale listings are supported")
                currency = required(row, "currency", 3).upper()
                if currency != country.currency:
                    raise ValueError("Currency must match the country's currency")
                url = required(row, "source_url", 1000)
                URL_CHECK(url)
                images = row.get("images")
                if not isinstance(images, list) or not 1 <= len(images) <= 30:
                    raise ValueError("Supply 1–30 authorized property image URLs")
                for img in images:
                    if not isinstance(img, str) or len(img) > 1000:
                        raise ValueError("Invalid image URL")
                    URL_CHECK(img)
                description = required(row, "description", 50000)
                district = row.get("district", "")
                if not isinstance(district, str) or len(district) > 120:
                    raise ValueError("Invalid district")
                rooms = {}
                for key in ("bedrooms", "bathrooms"):
                    if key in row:
                        val = row[key]
                        if type(val) is not int or not 0 <= val <= 100:
                            raise ValueError(f"Invalid {key}")
                        rooms[key] = val
                data = {**rooms, "title": required(row, "title", 200), "description": description,
                        "country": country, "city": city, "property_type": kind,
                        "price": positive_decimal(row,"price",Decimal("999999999999.99")),
                        "area_sqm": positive_decimal(row,"area_sqm",Decimal("999999.99")),
                        "currency": currency, "district": district, "source_url": url,
                        "source_updated_at": timezone.now(),
                        "listing_agency": owner.company_name, "contact_email": owner.email}
                prop = Property.objects.select_for_update().filter(owner=owner, listing_ref=ref).first()
                if prop is None:
                    created += 1
                    if opts["apply"]:
                        prop = Property.objects.create(owner=owner, listing_ref=ref, status=Status.PENDING, **data)
                else:
                    updated += 1
                    if opts["apply"]:
                        # Changes in identity/content require fresh moderation. Price-only updates retain review.
                        changed_content = any(getattr(prop,k) != v for k,v in data.items() if k not in {"price","source_updated_at"})
                        old_images = list(prop.images.order_by("position").values_list("url",flat=True))
                        if changed_content or old_images != images or prop.status == Status.ARCHIVED:
                            prop.status, prop.is_verified = Status.PENDING, False
                        for key,value in data.items():
                            setattr(prop,key,value)
                        prop.save()
                if opts["apply"] and prop is not None:
                    if list(prop.images.order_by("position").values_list("url",flat=True)) != images:
                        prop.images.all().delete()
                        PropertyImage.objects.bulk_create([PropertyImage(property=prop,url=image,position=i) for i,image in enumerate(images)])
            except (ValueError, ValidationError, Country.DoesNotExist, City.DoesNotExist, City.MultipleObjectsReturned) as exc:
                raise CommandError(f"Listing {len(seen)}: {exc}") from exc

        missing = Property.objects.filter(owner=owner, listing_ref__startswith=f"AG{owner.pk}-").exclude(listing_ref__in=seen).exclude(status=Status.ARCHIVED)
        archived = missing.count() if opts["archive_missing"] else 0
        if opts["apply"] and opts["archive_missing"]:
            missing.update(status=Status.ARCHIVED, is_verified=False)
        self.stdout.write(self.style.SUCCESS(f"{'Applied' if opts['apply'] else 'Dry run'}: created={created} updated={updated} archived={archived}"))
