from __future__ import annotations

from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver

from .models import Property, PriceChange
from .services.scoring import upsert_metric


@receiver(pre_save, sender=Property)
def capture_previous_price(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._previous_asking_price = None
    if raw or not instance.pk or (update_fields is not None and "price" not in update_fields):
        return
    instance._previous_asking_price = sender.objects.filter(pk=instance.pk).values_list(
        "price", "currency"
    ).first()


@receiver(post_save, sender=Property)
def refresh_metric(sender, instance: Property, created: bool, raw=False, **kwargs):
    if raw:
        return
    old = getattr(instance, "_previous_asking_price", None)
    if old and old[1] == instance.currency and old[0] != instance.price:
        PriceChange.objects.create(property=instance, previous_price=old[0], price=instance.price, currency=instance.currency)
    if not instance.is_external:
        upsert_metric(instance)
