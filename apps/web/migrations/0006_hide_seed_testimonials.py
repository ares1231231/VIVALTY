from django.db import migrations


def hide(apps, schema_editor):
    Testimonial = apps.get_model("web", "Testimonial")
    Testimonial.objects.filter(quote__in=[
        "Vivalty made finding our apartment in Alfama straightforward — clear photos, honest descriptions and a responsive agent.",
        "We compared neighbourhoods using the destination guides, then booked viewings within a week. The whole process felt calm and organised.",
        "As a first-time buyer in Dubai, having verified listings and WhatsApp contact made all the difference. Highly recommend.",
    ]).update(is_active=False)


class Migration(migrations.Migration):
    dependencies = [("web", "0005_staff_activity_alert")]
    operations = [migrations.RunPython(hide, migrations.RunPython.noop)]
