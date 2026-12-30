from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import TestCase, override_settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from apps.geo.models import Country, City
from apps.properties.models import Property, PriceChange, Status
from apps.properties.services.intelligence import price_insights, rental_scenario, eligible_listings
from apps.users.models import User, Role


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", ALLOWED_HOSTS=["testserver"])
class IntelligenceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("agency@example.com", "random-password", role=Role.OWNER, email_verified=True, company_name="Agency")
        cls.country, _ = Country.objects.get_or_create(code="PT", defaults={"name":"Portugal","currency":"EUR"})
        cls.city, _ = City.objects.get_or_create(country=cls.country, slug="testville", defaults={"name":"Testville"})
        cls.subject = cls.make_listing("Subject", 200000)
        for i in range(5):
            cls.make_listing(f"Peer {i}", 250000)

    @classmethod
    def make_listing(cls, title, price, **overrides):
        args = dict(owner=cls.owner, city=cls.city, country=cls.country, title=title, currency="EUR", area_sqm=Decimal("100"), price=Decimal(str(price)), is_verified=True, district="Centre")
        return Property.objects.create(**{**args, **overrides})

    def test_comparable_median_excludes_subject_and_other_currency(self):
        self.make_listing("Wrong currency", 1, currency="GBP")
        self.make_listing("Wrong size", 1, area_sqm=Decimal("30"))
        self.make_listing("Unreviewed", 1, is_verified=False)
        result = price_insights([self.subject])[self.subject.pk]
        self.assertEqual(result["count"], 5)
        self.assertEqual(result["level"], "district")
        self.assertEqual(result["discount"], Decimal(20))

    def test_insufficient_data(self):
        Property.objects.exclude(pk=self.subject.pk).update(is_verified=False)
        self.assertIsNone(price_insights([self.subject])[self.subject.pk]["benchmark"])

    def test_history_records_only_actual_same_currency_price_changes(self):
        self.subject.price = Decimal("180000")
        self.subject.save(update_fields=["price"])
        self.subject.save(update_fields=["price"])
        change = PriceChange.objects.get(property=self.subject)
        self.assertEqual(change.change_pct, Decimal("-10"))
        self.subject.currency = "GBP"
        self.subject.price = Decimal("155000")
        self.subject.save(update_fields=["currency","price"])
        self.assertEqual(PriceChange.objects.count(), 1)

    def test_calculator(self):
        result = rental_scenario(price=Decimal(100000), nightly_rate=Decimal(100), occupancy=Decimal(50), fees_pct=Decimal(20), annual_costs=Decimal(3000), purchase_cost_pct=Decimal(10))
        self.assertEqual(result["gross"], Decimal(18250))
        self.assertEqual(result["net"], Decimal(11600))

    def test_pages_and_archive_access(self):
        self.assertContains(self.client.get(reverse("web:intelligence")), "20.0% below")
        self.assertContains(self.client.get(self.subject.get_absolute_url()), "Property intelligence")
        self.assertContains(self.client.get(reverse("web:short_let"), {"currency":"EUR", "price":"100000", "nightly_rate":"100","occupancy":"50","fees_pct":"20","annual_costs":"3000","purchase_cost_pct":"10"}), "Net operating yield")
        self.subject.status=Status.ARCHIVED
        self.subject.save(update_fields=["status"])
        self.assertEqual(self.client.get(self.subject.get_absolute_url()).status_code,404)
        self.assertEqual(self.client.post(reverse("web:lead_create",args=[self.subject.pk])).status_code,404)

    def test_partner_feed_review_and_idempotence(self):
        row = dict(listing_ref="AA1", country_code="PT", city_slug=self.city.slug, property_type="apartment", transaction="sale",
            title="Partner property", description="Authorized listing", district="Centre", currency="EUR", price=200000, area_sqm=100,
            source_url="https://example.com/AA1", images=["https://example.com/photo.jpg"])
        with TemporaryDirectory() as dirname:
            file=Path(dirname)/"feed.json"
            file.write_text(json.dumps([row]))
            call_command("import_partner_listings",str(file),agency=self.owner.email,stdout=StringIO())
            self.assertFalse(Property.objects.filter(title="Partner property").exists())
            with self.assertRaises(CommandError):
                call_command("import_partner_listings",str(file),agency=self.owner.email,apply=True,stdout=StringIO())
            for _ in range(2):
                call_command("import_partner_listings",str(file),agency=self.owner.email,apply=True,authorized=True,stdout=StringIO())
            p=Property.objects.get(title="Partner property")
            self.assertEqual(p.status,Status.PENDING)
            self.assertFalse(p.is_verified)
            self.assertNotIn(p,eligible_listings())
            p.status=Status.ACTIVE; p.is_verified=True; p.save()
            row["price"]=180000
            file.write_text(json.dumps([row]))
            call_command("import_partner_listings",str(file),agency=self.owner.email,apply=True,authorized=True,stdout=StringIO())
            p.refresh_from_db()
            self.assertTrue(p.is_verified)
            self.assertEqual(p.price_changes.count(),1)

    def test_saved_search_alert_includes_drop_and_advances_cursor(self):
        from django.core import mail
        from django.utils import timezone
        from datetime import timedelta
        from apps.web.models import SavedSearch

        s = SavedSearch.objects.create(user=self.owner, label="Reviewed homes", query="currency=EUR&reviewed_only=1")
        cutoff = timezone.now() - timedelta(hours=1)
        SavedSearch.objects.filter(pk=s.pk).update(created_at=cutoff)
        Property.objects.update(created_at=cutoff-timedelta(days=1))
        self.subject.price=Decimal("190000")
        self.subject.save(update_fields=["price"])
        call_command("send_search_alerts",stdout=StringIO())
        self.assertTrue(any("price reduced" in msg.body for msg in mail.outbox))
        s.refresh_from_db()
        self.assertIsNotNone(s.last_sent_at)
        count=len(mail.outbox)
        call_command("send_search_alerts",stdout=StringIO())
        self.assertEqual(len(mail.outbox),count)

    def test_home_and_existing_price_explorer(self):
        self.assertContains(self.client.get(reverse("web:home")), "Property Intelligence")
        self.assertEqual(self.client.get(reverse("web:price_explorer")).status_code, 200)
        self.assertEqual(self.client.get(reverse("web:agencies")).status_code, 200)
