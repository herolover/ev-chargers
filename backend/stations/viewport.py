"""Answers "what's in this part of the map": individual stations, or clusters when there are too many.

Protocol (version 2), GET /api/stations?bbox=<west>,<south>,<east>,<north>&zoom=<z>[&free=1][&fast=1]
  free=1: only stations with a free socket; fast=1: only fast stations.

{
  "version": 2,
  "generatedAt": "2026-12-05T12:30:00Z",   # when the server last refreshed the data
  "stations": [ ...Station.to_protocol()... ]          # when the area holds <= MAX_STATIONS matches;
                                                       # + "live" (see live_status.py) if recently looked up
  -- or --
  "clusters": [                                        # otherwise: an approximation, one per grid cell
    {"lat": 52.1, "lon": 4.9, "stations": 120, "freeSockets": 80, "totalSockets": 260}
  ]                                                    # sockets: only stations with a live status
}
"""
import math
from bisect import bisect_left, bisect_right

from .model import format_timestamp

PROTOCOL_VERSION = 2
MAX_STATIONS = 4000  # central Amsterdam on a phone at zoom 13, plus margin, is ~2900
CLUSTER_CELL_PX = 80  # one cluster per 80x80 screen pixels
MAX_CLUSTERS = 2000  # bounds the work for any bbox/zoom combination a client sends
TILE_PX = 256


class InvalidView(ValueError):
    pass


class Snapshot:
    """All stations at one moment, indexed by longitude for fast area lookups. Read-only once built."""

    def __init__(self, cached_stations, generated_at):
        """cached_stations: Station.to_protocol() dicts, plus "_lookup" where live status is fetched on request."""
        self.generated_at = format_timestamp(generated_at)
        # station id -> {"feed": name, "ids": [...]}: server-side only, never sent to browsers
        self.lookups = {s["id"]: s.pop("_lookup") for s in cached_stations if "_lookup" in s}
        self.stations = sorted(cached_stations, key=lambda s: s["lon"])
        self._lons = [s["lon"] for s in self.stations]

    def view(self, query):
        """query: parsed with parse_query(). Returns the protocol document."""
        west, south, east, north = query["bbox"]
        matches = [
            s for s in self.stations[bisect_left(self._lons, west):bisect_right(self._lons, east)]
            if south <= s["lat"] <= north
            and (not query["free"] or (s["freeSockets"] or 0) > 0)
            and (not query["fast"] or s["fast"])
        ]
        document = {"version": PROTOCOL_VERSION, "generatedAt": self.generated_at}
        if len(matches) <= MAX_STATIONS:
            document["stations"] = matches
        else:
            document["clusters"] = _clusters(matches, query["bbox"], query["zoom"])
        return document


def parse_query(params):
    """params: dict of query-string lists (urllib.parse.parse_qs). Raises InvalidView."""
    try:
        west, south, east, north = (float(v) for v in params["bbox"][0].split(","))
        zoom = int(params["zoom"][0])
    except (KeyError, ValueError) as err:
        raise InvalidView("expected bbox=west,south,east,north and zoom") from err
    if not all(map(math.isfinite, (west, south, east, north))) or west > east or south > north:
        raise InvalidView("invalid bbox")
    clamp = lambda value, limit: max(-limit, min(limit, value))
    return {
        "bbox": (clamp(west, 180), clamp(south, 85), clamp(east, 180), clamp(north, 85)),
        "zoom": max(0, min(22, zoom)),
        "free": params.get("free") == ["1"],
        "fast": params.get("fast") == ["1"],
    }


def _clusters(stations, bbox, zoom):
    """Groups stations into a square grid on the Web Mercator map (as Leaflet draws it)."""
    # Coarsen the grid if the area would need too many cells (e.g. a client sending a huge bbox at zoom 22).
    while zoom > 0 and _cell_count(bbox, zoom) > MAX_CLUSTERS:
        zoom -= 1
    cells_per_world = TILE_PX * 2 ** zoom / CLUSTER_CELL_PX
    cells = {}
    for s in stations:
        key = (int(_x(s["lon"]) * cells_per_world), int(_y(s["lat"]) * cells_per_world))
        cell = cells.get(key)
        if cell is None:
            cell = cells[key] = [0, 0.0, 0.0, 0, 0]  # stations, sum lat, sum lon, free, total
        cell[0] += 1
        cell[1] += s["lat"]
        cell[2] += s["lon"]
        if s["freeSockets"] is not None:
            cell[3] += s["freeSockets"]
            cell[4] += s["totalSockets"]
    return [
        {"lat": round(lat / n, 5), "lon": round(lon / n, 5), "stations": n, "freeSockets": free, "totalSockets": total}
        for n, lat, lon, free, total in cells.values()
    ]


def _cell_count(bbox, zoom):
    west, south, east, north = bbox
    cells_per_world = TILE_PX * 2 ** zoom / CLUSTER_CELL_PX
    width = (_x(east) - _x(west)) * cells_per_world + 1
    height = (_y(south) - _y(north)) * cells_per_world + 1
    return width * height


# Web Mercator, 0..1 across the world (x from the antimeridian eastwards, y from the north edge down).
def _x(lon):
    return (lon + 180) / 360


def _y(lat):
    sin = math.sin(math.radians(lat))
    return 0.5 - math.log((1 + sin) / (1 - sin)) / (4 * math.pi)
