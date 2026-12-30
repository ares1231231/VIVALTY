from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("properties", "0011_quarantine_demo_listings")]
    operations = [
        migrations.AddField(model_name="property", name="source_license", field=models.CharField(blank=True, default="", max_length=100)),
        migrations.AddField(model_name="property", name="source_observed_on", field=models.DateField(blank=True, db_index=True, null=True)),
        migrations.AddField(model_name="property", name="source_added_on", field=models.DateField(blank=True, null=True)),
        migrations.AddField(model_name="property", name="source_terms_url", field=models.URLField(blank=True, default="", max_length=1000)),
        migrations.AddField(model_name="property", name="source_license_url", field=models.URLField(blank=True, default="", max_length=1000)),
    ]
