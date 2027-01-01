"""PropertyList v1, full snapshot, Spain sale-only pilot.

No use in the general Property table, valuation, ML, analytics or public API.
Sample data is for dry-run/test, never published.
"""
import re
from urllib.parse import urlsplit
from django.utils.dateparse import parse_datetime
from django.utils import timezone

from apps.properties.models import PropertyListListing


def _str(value, limit, *, required=True):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError("Invalid text field")
    return value


def _int(value, *, minimum=0):
    if type(value) is not int or not minimum <= value <= 10**12:
        raise ValueError("Invalid integer field")
    return value


def _date(value):
    try:
        dt = parse_datetime(value)
    except (TypeError, ValueError):
        dt = None
    if dt is None or timezone.is_naive(dt):
        raise ValueError("Expected timezone-aware source timestamp")
    return dt


def _url(value, *, provider=False):
    _str(value, 2000)
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or (provider and not (parsed.hostname == "propertylist.es" or parsed.hostname.endswith(".propertylist.es")))):
        raise ValueError("Invalid HTTPS URL")
    return value


def _array(obj, field):
    result = obj.get(field, [])
    if not isinstance(result, list):
        raise ValueError("Expected an array")
    return result


def _logo(listing, role):
    candidates = [x for x in _array(listing, "logos") if x.get("role") == role]
    for variant in ("wide_180", "wide_600", "square_300"):
        matching = [x for x in candidates if x.get("variant") == variant and x.get("scale") == 1]
        if matching:
            first = matching[0]
            return _url(first["url"], provider=True)
    if candidates:
        raise ValueError("No supported listing logo")
    return ""


def _details(listing):
    enquiry = listing["enquiry"]
    links = {x["lang"]: _url(x["url"], provider=True) for x in _array(enquiry, "urls")}
    if "en" not in links:
        raise ValueError("No English hosted enquiry route")
    descriptions = []
    for d in _array(listing, "descriptions"):
        descriptions.append({"lang": _str(d["lang"], 12), "text": _str(d["text"], 100000, required=False),
                             "machine_translated": d.get("machine_translated") is True})
    photos = sorted(_array(listing, "photos"), key=lambda photo: _int(photo["position"], minimum=1))
    if photos and [x["position"] for x in photos] != list(range(1, len(photos) + 1)):
        raise ValueError("Invalid photo order")
    facts = {}
    for group, fields in (("rooms", ("bedrooms", "bathrooms")), ("sizes", ("built_m2", "plot_m2", "terrace_m2"))):
        values = listing.get(group, {})
        facts.update({k: _int(values[k]) for k in fields if k in values})
    for field in ("energy_rating", "pool"):
        if field in listing:
            facts[field] = _str(listing[field], 32)
    for field in ("new_build", "leasehold"):
        if field in listing:
            if type(listing[field]) is not bool:
                raise ValueError("Invalid boolean")
            facts[field] = listing[field]
    return {
        "enquiry_links": links,
        "card_logo": _logo(listing, "card"),
        "detail_logo": _logo(listing, "detail"),
        "photos": [_url(x["url"]) for x in photos],
        "descriptions": descriptions,
        "features": [_str(x["label"], 250) for x in _array(listing, "features")],
        "facts": facts,
    }


def parse_snapshot(payload, *, expected_tag=None):
    """Return generation time, tag and validated records, without I/O or writes."""
    if payload["format"] != "propertylist_v1" or not re.fullmatch(r"1\.\d+", payload["version"]):
        raise ValueError("Unsupported feed format")
    generated_at = _date(payload["generated_at"])
    tag = _str(payload["portal"]["tag"], 64)
    if not re.fullmatch(r"[A-Za-z0-9]+", tag) or (expected_tag and expected_tag != tag):
        raise ValueError("Unexpected portal tag")
    agencies = _array(payload, "agencies")
    if _int(payload["agency_count"]) != len(agencies):
        raise ValueError("Agency count does not match snapshot")
    seen = set()
    agency_ids = set()
    records = []
    for agency in agencies:
        aid = _int(agency["id"], minimum=1)
        if aid in agency_ids:
            raise ValueError("Duplicate agency")
        agency_ids.add(aid)
        aname = _str(agency["name"], 250)
        listings = _array(agency, "listings")
        if _int(agency["listing_count"]) != len(listings):
            raise ValueError("Listing count does not match agency")
        for listing in listings:
            lid = _str(listing["id"], 96)
            ref = _str(listing["reference"], 96)
            if not re.fullmatch(r"PL\d+-" + re.escape(tag), ref):
                raise ValueError("Invalid reference")
            deal = listing["deal"]
            suffixes = {"sale": "", "long_term_rental": "-RENTAL", "holiday_rental": "-HOLIDAY"}
            if deal not in suffixes or lid != ref + suffixes[deal] or lid in seen:
                raise ValueError("Invalid or duplicate listing ID")
            seen.add(lid)
            location = listing["location"]
            if location.get("country") != "ES" or deal != "sale":
                continue
            price = listing["price"]
            if price["period"] != "total" or not re.fullmatch(r"[A-Z]{3}", price["currency"]):
                raise ValueError("Invalid price period or currency")
            records.append(PropertyListListing(
                listing_id=lid, reference=ref, agency_id=aid, agency_name=aname,
                town=_str(location.get("town", ""), 180, required=False),
                province=_str(location.get("province", ""), 180, required=False),
                area=_str(location.get("area", ""), 180, required=False),
                property_type=_str(listing["property_type"], 80),
                price=_int(price["amount"], minimum=1), currency=price["currency"],
                price_period=price["period"], source_updated_at=_date(listing["updated_at"]),
                details=_details(listing),
            ))
    if _int(payload["listing_count"]) != len(seen):
        raise ValueError("Listing count does not match snapshot")
    return generated_at, tag, records
