from decimal import Decimal

from django import forms
from django.shortcuts import render
from django.db.models import Q
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import timedelta

from apps.geo.models import Country
from apps.properties.models import PropertyType
from apps.properties.services.intelligence import eligible_listings, price_insights, latest_drops, rental_scenario


class SearchForm(forms.Form):
    country = forms.CharField(required=False, max_length=2)
    currency = forms.ChoiceField(choices=[(x,x) for x in ("EUR","GBP","CHF","AED")], required=False)
    city = forms.CharField(required=False, max_length=100)
    budget = forms.DecimalField(required=False, min_value=1, max_digits=14, decimal_places=2)
    sort = forms.ChoiceField(required=False, choices=[("value","Best price comparison"), ("drops","Recent price reductions"), ("new","Newest")])


class RentalForm(forms.Form):
    currency = forms.ChoiceField(choices=[(x,x) for x in ("EUR","GBP","CHF","AED")], initial="EUR")
    price = forms.DecimalField(min_value=1, max_digits=12, decimal_places=2, initial=250000)
    nightly_rate = forms.DecimalField(min_value=0, max_digits=8, decimal_places=2, initial=100)
    occupancy = forms.DecimalField(min_value=0, max_value=100, decimal_places=2, initial=55)
    fees_pct = forms.DecimalField(min_value=0, max_value=100, decimal_places=2, initial=20)
    annual_costs = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2, initial=4000)
    purchase_cost_pct = forms.DecimalField(min_value=0, max_value=100, decimal_places=2, initial=8)


def intelligence(request):
    form = SearchForm(request.GET)
    valid = form.is_valid()
    data = form.cleaned_data if valid else {}
    currency = data.get("currency") or "EUR"
    qs = eligible_listings().filter(currency=currency).select_related("city","country").prefetch_related("images")
    if data.get("country"):
        qs = qs.filter(country__code__iexact=data["country"])
    if data.get("city"):
        qs = qs.filter(Q(city__name__icontains=data["city"]) | Q(district__icontains=data["city"]))
    if data.get("budget") is not None:
        qs = qs.filter(price__lte=data["budget"])
    order = data.get("sort") or "value"
    if order == "drops":
        qs = qs.filter(price_changes__changed_at__gte=timezone.now()-timedelta(days=30)).distinct()
    # Bounded candidate set; show that scope explicitly, avoid unbounded in-memory sort.
    props = list(qs.order_by("-created_at")[:500])
    insights = price_insights(props)
    drops = latest_drops([p.pk for p in props])
    items = [{"p": p, "insight": insights.get(p.pk), "drop": drops.get(p.pk)} for p in props]
    if order == "drops":
        items = [x for x in items if x["drop"] and x["drop"].currency == x["p"].currency and x["drop"].price == x["p"].price and x["drop"].changed_at >= timezone.now()-timedelta(days=30)]
        items.sort(key=lambda x: x["drop"].changed_at, reverse=True)
    elif order == "value":
        items.sort(key=lambda x: (x["insight"] is not None and x["insight"]["discount"] is not None, (x["insight"] or {}).get("discount") if (x["insight"] or {}).get("discount") is not None else Decimal("-999")), reverse=True)
    page = Paginator(items, 18).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    alert_params = {"currency": currency, "reviewed_only": "1"}
    if data.get("country"): alert_params["country"] = data["country"]
    if data.get("city"): alert_params["search"] = data["city"]
    if data.get("budget") is not None: alert_params["price_max"] = str(data["budget"])
    return render(request,"web/intelligence.html", {"form": form, "countries": Country.objects.all(), "page": page,
        "query": params.urlencode(), "alert_params": alert_params, "days": 30, "currency": currency,
        "seo_title": "Property Intelligence · Vivalty"})


def short_let(request):
    initial = {key: request.GET[key] for key in ("price", "currency") if key in request.GET}
    form = RentalForm(request.GET if "nightly_rate" in request.GET else None, initial=initial)
    for field in form.fields.values():
        field.widget.attrs["class"] = "w-full rounded-lg border-ink-200"
    result = None
    if form.is_bound and form.is_valid():
        inputs = dict(form.cleaned_data)
        currency = inputs.pop("currency")
        result = rental_scenario(**inputs)
        result["currency"] = currency
    return render(request,"web/short_let.html", {"form":form,"result":result,"seo_title":"Short-let scenario calculator · Vivalty"})
