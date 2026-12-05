"""Luxembourg: Eco-Movement, the Luxembourg national access point (AFIR), all operators except Chargy.

DATEX II v3: one file with locations, one with live statuses, joined by site id.
"""
import xml.etree.ElementTree as ET

from ..model import Station, parse_timestamp

from .common import download, local_name

NAME = "eco-movement"
# Public token published by Eco-Movement on data.public.lu.
_TOKEN = "S76EiFxqRLlZLCGBxHgyqUbaeKc5Pewb4HnRF1EeBV"
LOCATIONS_URL = f"https://api.eco-movement.com/api/nap/datexii/locations?token={_TOKEN}"
STATUSES_URL = f"https://api.eco-movement.com/api/nap/datexii/statuses?token={_TOKEN}"


def fetch():
    return parse(download(LOCATIONS_URL), download(STATUSES_URL))


def parse(locations_raw, statuses_raw):
    statuses = _site_statuses(ET.fromstring(statuses_raw))
    stations = []
    for site in _children_named(ET.fromstring(locations_raw), "energyInfrastructureSite"):
        points = list(_children_named(site, "refillPoint"))
        if not points:
            continue
        status = statuses.get(site.get("id"), {"free": 0, "updated": None})
        stations.append(Station(
            id=f"LU-eco-{site.get('id')}",
            lat=_first_text(site, "latitude"),
            lon=_first_text(site, "longitude"),
            operator=_operator(site),
            free_sockets=min(status["free"], len(points)),
            total_sockets=len(points),
            fast=any((_first_text(p, "chargingMode") or "").endswith("DC") for p in points),
            status_updated_at=parse_timestamp(status["updated"]),
        ))
    return stations


def _site_statuses(root):
    """site id -> {"free": available charging points, "updated": ISO timestamp}"""
    result = {}
    for site in _children_named(root, "energyInfrastructureSiteStatus"):
        reference = next(_children_named(site, "reference"))
        result[reference.get("id")] = {
            "free": sum(e.text == "available" for e in _children_named(site, "status")),
            "updated": _first_text(site, "lastUpdated"),
        }
    return result


def _operator(site):
    operator = next(_children_named(site, "operator"), None)
    return _first_text(operator, "value") if operator is not None else None


def _children_named(element, name):
    return (e for e in element.iter() if local_name(e.tag) == name)


def _first_text(element, name):
    return next((e.text for e in _children_named(element, name)), None)
