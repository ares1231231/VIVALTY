import json
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from apps.properties.models import Property, Status
from apps.geo.models import Country
from apps.users.models import User


class AggregationTests(TestCase):
    def test_import_snapshot_deduplicates_and_displays_provenance(self):
        file = Path(__file__).resolve().parents[2] / "data/gatehouse_algarve_2026-12-30.json"
        data=json.loads(file.read_text())
        for row in data["listings"]:
            row["source_observed_on"]=timezone.localdate().isoformat()
            row["source_added_on"]=timezone.localdate().isoformat()
        with TemporaryDirectory() as folder:
            snapshot=Path(folder)/"snapshot.json"; snapshot.write_text(json.dumps(data))
            call_command("import_open_catalog",snapshot,stdout=StringIO())
            self.assertEqual(Property.objects.count(),0)
            with self.assertRaises(CommandError):
                call_command("import_open_catalog",snapshot,apply=True,stdout=StringIO())
            for _ in range(2):
                call_command("import_open_catalog",snapshot,apply=True,authorized=True,stdout=StringIO())
        self.assertEqual(Property.objects.count(),23)
        prop=Property.objects.first()
        self.assertFalse(prop.is_verified)
        self.assertFalse(prop.owner.is_active)
        self.assertFalse(prop.images.exists())
        self.assertContains(self.client.get(reverse("web:marketplace")), "External listing")
        page=self.client.get(prop.get_absolute_url())
        self.assertContains(page, "Visit original listing")
        self.assertContains(page, "CC BY-SA 4.0")
        self.assertContains(page,prop.source_url)
        self.assertNotContains(page,"lead_form")
        self.assertEqual(self.client.post(reverse("web:lead_create",args=[prop.pk])).status_code,404)
        Property.objects.all().update(source_observed_on=timezone.localdate()-timedelta(days=46))
        call_command("expire_external_listings",stdout=StringIO())
        self.assertFalse(Property.objects.filter(status=Status.ACTIVE).exists())

    def test_authorized_kyero_multicountry(self):
        agency=User.objects.create_user(email="agency@example.com",password="example",role="owner",email_verified=True)
        for code,name,town in (("ES","Spain","Valencia"),("FR","France","Nice")):
            Country.objects.create(code=code,name=name,currency="EUR")
            with TemporaryDirectory() as folder:
                xml=Path(folder)/"feed.xml"
                xml.write_text(f"""<root><property><id>abc-1-{code}</id><price>300000</price>
                <currency>EUR</currency><price_freq>sale</price_freq><type>apartment</type>
                <country>{name}</country><town>{town}</town><beds>2</beds><baths>1</baths>
                <surface_area><built>80</built></surface_area><desc><en>Test fixture</en></desc>
                <url><en>https://example.com/{code}/abc</en></url><images><image><url>https://example.com/photo.jpg</url></image></images>
                </property></root>""")
                call_command("import_partner_listings",xml,format="kyero",country=code,agency=agency.email,apply=True,authorized=True,stdout=StringIO())
        self.assertEqual(Property.objects.filter(status=Status.PENDING).count(),2)
        self.assertEqual(set(Property.objects.values_list("country__code",flat=True)),{"ES","FR"})
