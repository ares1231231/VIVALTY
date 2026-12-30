from django.db import migrations


def quarantine(apps, schema_editor):
    Property = apps.get_model("properties", "Property")
    User = apps.get_model("users", "User")
    demo = User.objects.filter(email__in=["demo-owner@vivalty.app", "editorial@vivalty.app"])
    Property.objects.filter(owner__in=demo, listing_ref__startswith="VVT-", status="active").update(
        status="archived", is_verified=False, is_featured=False
    )
    # Publicly distributed seed account credentials must not grant production access.
    demo.filter(is_staff=False, is_superuser=False).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("properties", "0010_property_district_property_source_updated_at_and_more")]
    operations = [migrations.RunPython(quarantine, migrations.RunPython.noop)]
