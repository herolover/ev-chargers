"""Belgium: Eco-Movement, the Belgian national access point (AFIR). Needs ECO_MOVEMENT_BE_TOKEN.

Docs: https://developers.eco-movement.com/docs/belgium-datex-ii-api.md
Locations come as DATEX II v3 JSON, 1000 sites per page. Live status is only served one charging
point at a time, at most one request per 10 s per IP: all of Belgium (~70k points) would take over
a week. So stations come without status (shown grey), and lookup_status() checks single points
when someone opens a station (see stations/live_status.py).
"""
import json
import os
import re
import urllib.error
import urllib.parse

from ..model import Point, Price, Station, distinct_prices, parse_timestamp, point_status, with_vat

from .common import FAST_KW, Pacer, fetch_url

NAME = "eco-movement-be"
REFRESH_SECONDS = 24 * 3600  # locations change daily at most (Eco-Movement rebuilds them every 24 h)
TOKEN = os.environ.get("ECO_MOVEMENT_BE_TOKEN", "").strip()
BASE_URL = "https://nap-be.eco-movement.com/datex2/v1"
MAX_PAGES = 100  # ~18 today; a guard against a pagination loop

# API limits: 1 request per 10 s per IP across all endpoints, 30 location pages per hour,
# 2 status requests per minute per charging point. Every request we send goes through this pacer.
PACER = Pacer(interval=11)
DEFAULT_BACK_OFF_SECONDS = 120


def fetch():
    stations, url = [], f"{BASE_URL}/locations"
    for _ in range(MAX_PAGES):
        body, headers = _get(url)
        stations += parse(json.loads(body))
        url = _next_page(headers.get("Link", ""))
        if url is None:
            return stations
    raise RuntimeError(f"more than {MAX_PAGES} pages of locations")


def lookup_status(point_id):
    """One charging point's live status -> model.Point."""
    body, _ = _get(f"{BASE_URL}/status/{urllib.parse.quote(point_id, safe='*')}")
    document = json.loads(body)
    for publication in document["messageContainer"]["payload"]:
        for site in publication["aegiEnergyInfrastructureStatusPublication"]["energyInfrastructureSiteStatus"]:
            for station in site.get("energyInfrastructureStationStatus", []):
                for point in station.get("refillPointStatus", []):
                    status = point["aegiElectricChargingPointStatus"]
                    return Point(point_status(status["status"]["value"]), parse_timestamp(status.get("lastUpdated")))
    raise ValueError(f"no status for {point_id}")


def parse(document):
    stations = []
    for table in document["aegiEnergyInfrastructureTablePublication"]["energyInfrastructureTable"]:
        for site in table["energyInfrastructureSite"]:
            points = [
                refill["aegiElectricChargingPoint"]
                for station in site.get("energyInfrastructureStation", [])
                for refill in station.get("refillPoint", [])
            ]
            coordinates = _coordinates(site)
            if not points or coordinates is None:
                continue
            stations.append(Station(
                id=f"BE-eco-{site['idG']}",
                lat=coordinates["latitude"],
                lon=coordinates["longitude"],
                operator=_text(site.get("energyDistributor", {}).get("afacAnOrganisation", {}).get("name")),
                free_sockets=None,
                total_sockets=len(points),
                fast=any(_is_fast(point) for point in points),
                status_lookup_ids=tuple(filter(None, map(_point_id, points))),
                prices=distinct_prices(map(_ad_hoc_price, points)),
            ))
    return stations


def _get(url):
    PACER.wait()
    try:
        return fetch_url(url, {"Authorization": f"Bearer {TOKEN}"})
    except urllib.error.HTTPError as err:
        if err.code == 429:
            retry_after = err.headers.get("Retry-After", "")
            PACER.back_off(int(retry_after) if retry_after.isdigit() else DEFAULT_BACK_OFF_SECONDS)
        raise


def _next_page(link_header):
    match = re.search(r'<([^>]+)>\s*;\s*rel="next"', link_header)
    # Only ever follow links back to the same API: the token goes with every request.
    return match[1] if match and match[1].startswith(f"{BASE_URL}/") else None


def _coordinates(site):
    for entrance in site.get("entrance", []):
        coordinates = entrance.get("locAreaLocation", {}).get("coordinatesForDisplay")
        if coordinates:
            return coordinates
    return None


def _is_fast(point):
    powers = point.get("availableChargingPower") or [0]
    return point.get("currentType", {}).get("value") == "dc" or max(powers) >= FAST_KW * 1000


def _ad_hoc_price(point):
    """The point's ad-hoc energy rate -> Price incl. VAT (the feed publishes prices without VAT)."""
    for product in point.get("energyProduct") or []:
        for rate in (product.get("aegiElectricEnergy") or {}).get("energyRate") or []:
            if (rate.get("ratePolicy") or {}).get("value") != "adHoc":
                continue
            values = {}
            for price in rate.get("energyPrice") or []:
                kind = (price.get("priceType") or {}).get("value")
                amount = price.get("value") if price.get("taxIncluded") else with_vat(price.get("value"), price.get("taxRate"))
                values.setdefault(kind, amount)  # the first group (priceGroupIndex 0) of each kind
            per_minute = values.get("pricePerMinute")
            if any(values.values()):
                return Price(per_kwh=values.get("pricePerKWh"), per_session=values.get("flatRate"),
                             per_hour=per_minute * 60 if per_minute else None,
                             currency=(rate.get("applicableCurrency") or ["EUR"])[0])
    return None


def _point_id(point):
    """The id the status endpoint takes: the EVSE id (BE*ENE*E...), not the DATEX idG."""
    for connector in point.get("connector", []):
        for identifier in connector.get("externalIdentifier", []):
            if identifier.get("typeOfIdentifier", {}).get("extendedValueG") == "evseId":
                return identifier["identifier"]
    return None


def _text(multilingual):
    values = (multilingual or {}).get("values") or [{}]
    return values[0].get("value")
