"""Normalize agency-supplied Kyero-format sale inventory.

Requires original public listing URLs and photos authorized for syndication.
The agency's feed is read locally, never fetched from Kyero itself.
"""
import hashlib
from defusedxml import ElementTree as ET
from django.utils.text import slugify

TYPES = {
    "apartment":"apartment","flat":"apartment","penthouse":"apartment","studio":"studio",
    "villa":"villa_house","house":"villa_house","town house":"villa_house",
    "townhouse":"villa_house","country house":"villa_house","finca":"villa_house",
    "land":"land","plot":"land","commercial":"commercial","office":"office",
}
COUNTRIES = {"spain":"ES","france":"FR","portugal":"PT","italy":"IT","united kingdom":"GB","switzerland":"CH","united arab emirates":"AE","cyprus":"CY","greece":"GR"}


def parse_kyero(path, country):
    root = ET.parse(path).getroot()
    props = root.findall("./property")
    if not props:
        raise ValueError("No property records in XML")
    rows = []
    for p in props:
        def value(name, default=""):
            return (p.findtext(name) or default).strip()
        freq = value("price_freq").lower()
        if freq not in {"sale",""}:
            continue
        if not freq:
            raise ValueError("Explicit sale price_freq required")
        raw_country = value("country", country).lower()
        code = COUNTRIES.get(raw_country, raw_country.upper())
        if code != country:
            raise ValueError("Feed country differs from configured country")
        town = value("town")
        kind = TYPES.get(value("type").lower())
        raw_id = value("id")
        description = value("desc/en") or value("desc/fr") or value("desc/es") or value("desc/pt") or value("desc/it")
        source_url = value("url/en") or value("url/fr") or value("url/es") or value("url/pt") or value("url/it") or value("url")
        if not (town and kind and raw_id and description and source_url):
            raise ValueError("Missing required town/type/id/description/original URL")
        row = {
            "listing_ref": "K-"+hashlib.sha256(raw_id.encode()).hexdigest()[:32],
            "country_code":code,"city_slug":slugify(town),"city_name":town,"property_type":kind,
            "transaction":"sale","title":f"{value('type').title()} for sale · {town}"[:200],
            "description":description,"district":"","currency":value("currency").upper(),
            "price":value("price"),"area_sqm":value("surface_area/built") or value("surface_area/plot"),
            "source_url":source_url,"images":[(el.text or "").strip() for el in p.findall("images/image/url")][:30],
        }
        for key, xml in (("bedrooms","beds"),("bathrooms","baths")):
            if v := value(xml):
                row[key] = int(v)
        rows.append(row)
    if not rows:
        raise ValueError("No eligible sale listings")
    return rows
