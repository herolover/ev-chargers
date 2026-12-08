"""Luxembourg: Eco-Movement, the Luxembourg national access point (AFIR), all operators except Chargy.

DATEX II v3: one file with locations, one with live statuses, joined by site id.
"""
import xml.etree.ElementTree as ET

from ..model import Point, Price, Station, distinct_prices, parse_timestamp, point_status, with_vat

from .common import download, local_name

NAME = "eco-movement-lu"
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
        status = statuses.get(site.get("id"), {"free": 0, "updated": None, "points": (), "prices": ()})
        stations.append(Station(
            id=f"LU-eco-{site.get('id')}",
            lat=_first_text(site, "latitude"),
            lon=_first_text(site, "longitude"),
            operator=_operator(site),
            free_sockets=min(status["free"], len(points)),
            total_sockets=len(points),
            fast=any((_first_text(p, "chargingMode") or "").endswith("DC") for p in points),
            status_updated_at=parse_timestamp(status["updated"]),
            points=status["points"] if len(status["points"]) == len(points) else (),
            prices=status["prices"],
        ))
    return stations


def _site_statuses(root):
    """site id -> {"free": available points, "updated": ISO timestamp, "points": (Point, ...), "prices": (Price, ...)}"""
    result = {}
    for site in _children_named(root, "energyInfrastructureSiteStatus"):
        reference = next(_children_named(site, "reference"))
        result[reference.get("id")] = {
            "free": sum(e.text == "available" for e in _children_named(site, "status")),
            "updated": _first_text(site, "lastUpdated"),
            "points": tuple(point for station in _children_named(site, "energyInfrastructureStationStatus")
                            for point in _points(station)),
            "prices": distinct_prices(map(_price, _children_named(site, "newRates"))),
        }
    return result


def _points(station_status):
    """Times are reported per station: they date a point's status only when it's the station's only point."""
    statuses = [e.text for e in _children_named(station_status, "status")]
    since = parse_timestamp(_first_text(station_status, "lastUpdated")) if len(statuses) == 1 else None
    return [Point(point_status(status), since) for status in statuses]


def _price(rates):
    """A rate table -> Price incl. VAT: "perUnit" lines are per kWh, "flatRate" per session."""
    values = {}
    for line in _children_named(rates, "rateLine"):
        tax = next(_children_named(line, "rateLineTax"), None)
        included = tax is not None and _first_text(tax, "taxIncluded") == "true"
        value = float(_first_text(line, "value") or 0)
        rate = _first_text(tax, "taxRate") if tax is not None else None
        values.setdefault(_first_text(line, "rateLineType"), value if included else with_vat(value, rate))
    if not any(values.values()):
        return None
    return Price(per_kwh=values.get("perUnit"), per_session=values.get("flatRate"))


def _operator(site):
    operator = next(_children_named(site, "operator"), None)
    return _first_text(operator, "value") if operator is not None else None


def _children_named(element, name):
    return (e for e in element.iter() if local_name(e.tag) == name)


def _first_text(element, name):
    return next((e.text for e in _children_named(element, name)), None)
