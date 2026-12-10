"""Netherlands: NDW, the Dutch national access point (AFIR). Every public charger, all operators.

NDW's OCPI files: every location with each charging point (EVSE) and its own status and last update,
regenerated every minute (180 MB of JSON, so it's read one location at a time), and the operators' ad-hoc
tariffs, evaluated for the current time (see ocpi_tariffs.py). Some operators publish no tariffs (e.g.
TotalEnergies: ~1% of its connectors).
"""
import gzip
import io

from ..model import FREE, UNKNOWN, Point, Station, central_european_now, distinct_prices, parse_timestamp, point_status

from . import ocpi_tariffs
from .common import FAST_KW, download, iter_json_array

NAME = "ndw"
URL = "https://opendata.ndw.nu/charging_point_locations_ocpi.json.gz"
TARIFFS_URL = "https://opendata.ndw.nu/charging_point_tariffs_ocpi.json.gz"
GONE = {"REMOVED", "PLANNED"}  # listed, but not usable charging points


def fetch():
    with _open_gzipped_json(TARIFFS_URL) as text:
        tariffs = ocpi_tariffs.load(text)
    now = central_european_now()
    with _open_gzipped_json(URL) as text:
        return [station for location in iter_json_array(text) if (station := parse_location(location, tariffs, now))]


def _open_gzipped_json(url):
    return gzip.open(io.BytesIO(download(url)), "rt", encoding="utf-8")


def parse_location(location, tariffs=None, now=None):
    """One OCPI Location -> Station, or None when it has no usable charging points.
    tariffs: ocpi_tariffs.load() result; now: local time to price for."""
    evses = [evse for evse in location.get("evses") or [] if evse.get("status") not in GONE]
    coordinates = location.get("coordinates") or {}
    if not evses or not coordinates.get("latitude"):
        return None
    points = tuple(Point(point_status(evse.get("status")), parse_timestamp(evse.get("last_updated"))) for evse in evses)
    updated = [point.since for point in points if point.since]
    return Station(
        id=f"NL-{location.get('party_id')}-{location['id']}",
        lat=coordinates["latitude"],
        lon=coordinates["longitude"],
        operator=(location.get("operator") or {}).get("name"),
        # No status for any point (the operator doesn't send it): unknown, not "0 free".
        free_sockets=None if all(p.status == UNKNOWN for p in points) else sum(p.status == FREE for p in points),
        total_sockets=len(points),
        fast=any(_is_fast(connector) for evse in evses for connector in evse.get("connectors") or []),
        status_updated_at=max(updated, default=None),
        points=points,
        prices=distinct_prices(
            ocpi_tariffs.price_now(tariffs[tariff_id], now)
            for evse in evses for connector in evse.get("connectors") or []
            for tariff_id in (connector.get("tariff_ids") or [])[:1] if tariffs and tariff_id in tariffs
        ),
    )


def _is_fast(connector):
    return (connector.get("power_type") or "").startswith("DC") or (connector.get("max_electric_power") or 0) >= FAST_KW * 1000
