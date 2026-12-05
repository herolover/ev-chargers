"""Netherlands: NDW, the Dutch national access point (AFIR). Every public charger, all operators."""
import gzip
import json

from ..model import Station, parse_timestamp

from .common import download

NAME = "ndw"
URL = "https://opendata.ndw.nu/charging_point_locations.geojson.gz"


def fetch():
    return parse(gzip.decompress(download(URL)))


def parse(raw):
    stations = []
    for feature in json.loads(raw)["features"]:
        p = feature["properties"]
        sockets = p["availabilities"]
        total = sum(s["total"] for s in sockets)
        if total == 0:
            continue
        lon, lat = feature["geometry"]["coordinates"][:2]
        stations.append(Station(
            id=feature["id"],
            lat=lat,
            lon=lon,
            operator=p.get("operator_name"),
            free_sockets=sum(s["available"] for s in sockets),
            total_sockets=total,
            fast=any(s["power_type"] == "DC" for s in sockets),
            status_updated_at=parse_timestamp(p.get("last_updated")),
        ))
    return stations
