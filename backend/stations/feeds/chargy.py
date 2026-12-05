"""Luxembourg: Chargy, the national public charging network (published on data.public.lu).

The KML has one Placemark per location; each "chargingdevice" Data element holds JSON
with the live status of every connector.
"""
import json
import xml.etree.ElementTree as ET

from ..model import Station

from .common import FAST_KW, download, local_name

NAME = "chargy"
# Public key published by Chargy on data.public.lu ("Bornes de chargement publiques").
URL = "https://my.chargy.lu/b2bev-external-services/resources/kml?API-KEY=486ac6e4-93b8-4369-9c6a-28f7c4e1a81f"


def fetch():
    return parse(download(URL))


def parse(raw):
    stations = []
    for placemark in ET.fromstring(raw).iter("{http://www.opengis.net/kml/2.2}Placemark"):
        devices = [json.loads(value.text) for value in _device_values(placemark)]
        connectors = [c for d in devices for c in d["connectors"]]
        if not connectors:
            continue
        lon, lat = _text(placemark, "coordinates").split(",")[:2]
        stations.append(Station(
            id=f"LU-chargy-{devices[0]['id']}",
            lat=lat,
            lon=lon,
            operator="Chargy",
            free_sockets=sum(c["description"] == "AVAILABLE" for c in connectors),
            total_sockets=len(connectors),
            fast=any(c["maxchspeed"] >= FAST_KW for c in connectors),
            status_updated_at=None,  # the feed has no timestamps
        ))
    return stations


def _device_values(placemark):
    for data in placemark.iter():
        if local_name(data.tag) == "Data" and data.get("name") == "chargingdevice":
            yield next(v for v in data if local_name(v.tag) == "value")


def _text(element, name):
    return next(e.text for e in element.iter() if local_name(e.tag) == name)
