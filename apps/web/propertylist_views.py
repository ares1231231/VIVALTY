"""Public HTML only, separate from Vivalty scores, APIs and analytics."""
import os
from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django_ratelimit.decorators import ratelimit

from apps.properties.models import PropertyListListing, PropertyListSync


def available():
    # Fail closed when the source has not been observed within a day.
    return os.getenv("PROPERTYLIST_APPROVED") == "1" and PropertyListSync.objects.filter(
        key="spain", fetched_at__gt=timezone.now() - timedelta(hours=24),
    ).exists()


def _require_available():
    if not available():
        raise Http404("Catalogue unavailable")


@never_cache
@ratelimit(key="ip", rate="45/m", block=True)
def catalogue(request):
    _require_available()
    qs = PropertyListListing.objects.all()
    search = request.GET.get("search", "").strip()[:120]
    if search:
        qs = qs.filter(Q(town__icontains=search) | Q(province__icontains=search) |
                       Q(area__icontains=search) | Q(property_type__icontains=search) |
                       Q(agency_name__icontains=search) | Q(reference__iexact=search))
    price_max = request.GET.get("price_max", "")
    if price_max.isascii() and price_max.isdigit() and len(price_max) <= 12:
        qs = qs.filter(currency="EUR", price__lte=int(price_max))
    ordering = "-price" if request.GET.get("sort") == "high" else "price"
    page = Paginator(qs.order_by(ordering, "listing_id"), 24).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "web/propertylist_catalogue.html", {
        "page": page, "search": search, "price_max": price_max,
        "sort": request.GET.get("sort", ""), "query": params.urlencode(),
        "seo_title": "Homes for sale in Spain · Vivalty",
        "seo_description": "Search Spanish agency properties supplied through PropertyList.",
    })


@never_cache
@ratelimit(key="ip", rate="60/m", block=True)
def detail(request, listing_id):
    _require_available()
    item = get_object_or_404(PropertyListListing, pk=listing_id)
    language = getattr(request, "LANGUAGE_CODE", "en").split("-")[0]
    descriptions = item.details["descriptions"]
    selected = next((d for d in descriptions if d["lang"] == language), None)
    selected = selected or next((d for d in descriptions if d["lang"] == "en"), None)
    selected = selected or (descriptions[0] if descriptions else None)
    links = item.details["enquiry_links"]
    return render(request, "web/propertylist_detail.html", {
        "item": item, "description": selected, "all_descriptions": descriptions,
        "enquiry": links.get(language, links["en"]),
        "seo_title": f"{item.title} · {item.reference} · Vivalty",
    })
