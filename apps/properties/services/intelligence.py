"""Explainable, observed asking-price comparisons and user-input rental scenarios."""
from collections import defaultdict
from decimal import Decimal
from statistics import median

from django.db.models import F
from apps.properties.models import Property, PropertyType, Status, PriceChange

RESIDENTIAL = (PropertyType.APARTMENT, PropertyType.STUDIO, PropertyType.VILLA_HOUSE)
MIN_PEERS = 5
DEMO_OWNERS = ("demo-owner@vivalty.app", "editorial@vivalty.app")


def eligible_listings():
    return Property.objects.filter(
        status=Status.ACTIVE, is_verified=True, property_type__in=RESIDENTIAL,
        price__gt=0, area_sqm__gt=0,
    ).exclude(owner__email__in=DEMO_OWNERS)


def price_insights(properties):
    """Use same city/district, type, currency and 25% size band; exclude subject.
    Median represents asking prices in Vivalty, never completed transactions.
    """
    props = list(properties)
    groups = defaultdict(list)
    for pk, city, district, kind, currency, price, area in eligible_listings().filter(
        city_id__in={p.city_id for p in props}
    ).values_list("pk", "city_id", "district", "property_type", "currency", "price", "area_sqm"):
        groups[(city, kind, currency)].append((pk, district.strip().casefold(), area, price / area))
    result = {}
    for p in props:
        if not p.area_sqm or p.area_sqm <= 0 or p.price <= 0:
            continue
        rate = p.price / p.area_sqm
        peers = [
            (district, ppm) for pk, district, area, ppm in groups[(p.city_id, p.property_type, p.currency)]
            if pk != p.pk and p.area_sqm * Decimal(".75") <= area <= p.area_sqm * Decimal("1.25")
        ]
        district = p.district.strip().casefold()
        local = [ppm for d, ppm in peers if district and d == district]
        sample = local if len(local) >= MIN_PEERS else [ppm for _, ppm in peers]
        benchmark = median(sample) if len(sample) >= MIN_PEERS else None
        result[p.pk] = {
            "ppm": rate, "benchmark": benchmark, "count": len(sample),
            "level": "district" if len(local) >= MIN_PEERS else "city",
            "discount": (1 - rate / benchmark) * 100 if benchmark else None,
        }
    return result


def latest_drops(ids):
    latest = {}
    for change in PriceChange.objects.filter(property_id__in=ids).order_by("property_id", "-changed_at", "-pk"):
        if change.property_id not in latest:
            latest[change.property_id] = change
    return {pk: change for pk, change in latest.items() if change.price < change.previous_price}


def rental_scenario(*, price, nightly_rate, occupancy, fees_pct, annual_costs, purchase_cost_pct):
    """Unlevered pre-tax scenario, not a prediction: all assumptions are supplied."""
    gross = nightly_rate * 365 * occupancy / 100
    fees = gross * fees_pct / 100
    net = gross - fees - annual_costs
    capital = price * (1 + purchase_cost_pct / 100)
    return {"gross": gross, "net": net, "capital": capital,
            "gross_yield": gross / capital * 100, "net_yield": net / capital * 100}
