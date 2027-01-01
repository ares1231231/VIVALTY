import copy
import io
import json
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.properties.models import Property, PropertyListListing, PropertyListSync
from apps.properties.services.propertylist_feed import parse_snapshot


def fixture():
    now = timezone.now().isoformat()
    listing = {
        "id": "PL88-VT", "reference": "PL88-VT", "deal": "sale",
        "created_at": now, "updated_at": now,
        "price": {"amount": 300000, "currency": "EUR", "period": "total"},
        "property_type": "apartment", "new_build": False,
        "location": {"country": "ES", "town": "Marbella", "province": "Málaga"},
        "rooms": {"bedrooms": 2, "bathrooms": 1},
        "sizes": {"built_m2": 90},
        "energy_rating": "C",
        "photos": [{"position": 1, "url": "https://img.example.org/a.jpg"}],
        "logos": [
            {"role": "card", "variant": "wide_180", "scale": 1,
             "url": "https://propertylist.es/l/card.png"},
            {"role": "detail", "variant": "wide_600", "scale": 1,
             "url": "https://propertylist.es/l/detail.png"},
        ],
        "enquiry": {"urls": [{"lang": "en", "url": "https://propertylist.es/en/e/PL88-VT"}]},
        "descriptions": [{"lang": "en", "text": "Agency description"}],
    }
    return {"format": "propertylist_v1", "version": "1.0", "generated_at": now,
            "portal": {"tag": "VT"}, "agency_count": 1, "listing_count": 1,
            "agencies": [{"id": 1, "name": "Example Agency", "listing_count": 1,
                          "listings": [listing]}]}


class FakeResponse:
    status_code = 200
    def __init__(self, data):
        self.data = data
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def iter_content(self, size):
        yield json.dumps(self.data).encode()


@override_settings(RATELIMIT_ENABLE=False)
class PropertyListTests(TestCase):
    def test_sample_does_not_write(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "sample.json"
            file.write_text(json.dumps(fixture()))
            call_command("sync_propertylist", sample=file, stdout=io.StringIO())
            self.assertEqual(PropertyListListing.objects.count(), 0)
            with self.assertRaises(CommandError):
                call_command("sync_propertylist", sample=file, apply=True)

    def test_feed_validation_fails_closed(self):
        data = fixture()
        data["listing_count"] = 2
        with self.assertRaises(ValueError):
            parse_snapshot(data)
        data = fixture()
        data["agencies"][0]["listings"][0]["enquiry"]["urls"][0]["url"] = "https://elsewhere.example/x"
        with self.assertRaises(ValueError):
            parse_snapshot(data)
        with self.assertRaises(ValueError):
            parse_snapshot(fixture(), expected_tag="OTHER")

    def test_live_sync_and_complete_withdrawal(self):
        env = {"PROPERTYLIST_APPROVED": "1", "PROPERTYLIST_FEED_URL": "https://partners.propertylist.es/feeds/test.json",
               "PROPERTYLIST_PORTAL_TAG": "VT"}
        data = fixture()
        with patch.dict("os.environ", env), patch("requests.get", return_value=FakeResponse(data)):
            call_command("sync_propertylist", apply=True, stdout=io.StringIO())
        self.assertEqual(PropertyListListing.objects.count(), 1)
        self.assertEqual(Property.objects.count(), 0)
        bad = copy.deepcopy(data)
        bad["listing_count"] = 0
        with patch.dict("os.environ", env), patch("requests.get", return_value=FakeResponse(bad)):
            with self.assertRaises(CommandError):
                call_command("sync_propertylist", apply=True)
        self.assertEqual(PropertyListListing.objects.count(), 1)
        empty = {**data, "agencies": [], "agency_count": 0, "listing_count": 0}
        with patch.dict("os.environ", env), patch("requests.get", return_value=FakeResponse(empty)):
            call_command("sync_propertylist", apply=True, stdout=io.StringIO())
        self.assertEqual(PropertyListListing.objects.count(), 0)

    def test_html_routes_and_stale_hidden(self):
        _, tag, rows = parse_snapshot(fixture())
        PropertyListListing.objects.bulk_create(rows)
        state = PropertyListSync.objects.create(key="spain", fetched_at=timezone.now(), portal_tag=tag)
        url = reverse("web:propertylist_catalogue")
        detail_url = reverse("web:propertylist_detail", args=["PL88-VT"])
        with patch.dict("os.environ", {"PROPERTYLIST_APPROVED": "0"}):
            self.assertEqual(self.client.get(url).status_code, 404)
        with patch.dict("os.environ", {"PROPERTYLIST_APPROVED": "1"}):
            listing = self.client.get(url)
            self.assertContains(listing, "Example Agency")
            self.assertContains(listing, "https://propertylist.es/l/card.png")
            detail = self.client.get(detail_url)
            self.assertContains(detail, "PL88-VT")
            self.assertContains(detail, "https://propertylist.es/l/detail.png")
            self.assertContains(detail, "https://propertylist.es/en/e/PL88-VT")
            self.assertContains(detail, "Energy rating: C")
            self.assertNotContains(detail, "Investment Score")
            self.assertContains(detail, "Your enquiry and contact details will go to PropertyList")
            state.fetched_at = timezone.now() - timedelta(hours=25)
            state.save()
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.get(detail_url).status_code, 404)
