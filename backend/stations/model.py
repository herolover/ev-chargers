"""The normalised station model.

Every feed (see feeds/) converts its own format into `Station` objects; nothing downstream
(aggregator, HTTP layer, frontend) knows which feed a station came from.

Station in protocol form (see viewport.py for the /api/stations document):
  {
    "id": "NL-TCB-2FC5D8E2-...",                 # unique across all feeds
    "lat": 52.36043, "lon": 4.647108,            # WGS84
    "operator": "TotalEnergies",
    "freeSockets": 1,                            # sockets available right now, or null if the feed has no live status
    "totalSockets": 2,                           # all sockets, incl. occupied or out of order
    "fast": false,                               # has DC / >= 50 kW charging
    "statusUpdatedAt": "2026-12-04T21:03:57Z",   # last status change, or null if unknown
    "statusOnRequest": false,                    # live status can be asked for: /api/stations/<id>/status
    "points": [{"status": "occupied", "since": "2026-12-07T19:50:02Z"}]   # optional: per charging point when the
  }                # feed reports it; status: free | occupied | unavailable | unknown; since: last update or null
"""
from dataclasses import dataclass
from datetime import datetime, timezone

UNKNOWN_OPERATOR = "Unknown operator"


FREE, OCCUPIED, UNAVAILABLE, UNKNOWN = "free", "occupied", "unavailable", "unknown"
_OCCUPIED = {"charging", "occupied", "blocked", "reserved"}


def point_status(feed_status):
    """A feed's status word (OCPI 'CHARGING', DATEX 'charging', 'outOfOrder', ...) -> one of
    FREE, OCCUPIED, UNAVAILABLE (out of order, inoperative) or UNKNOWN (the operator sends no status)."""
    word = (feed_status or "").replace("_", "").lower()
    if word == "available":
        return FREE
    if word in _OCCUPIED:
        return OCCUPIED
    return UNKNOWN if word in ("", "unknown") else UNAVAILABLE


@dataclass
class Point:
    """One charging point, for feeds that report status per point."""
    status: str  # FREE, OCCUPIED, UNAVAILABLE or UNKNOWN
    since: datetime | None = None  # when the feed last updated it (in practice: its last status change)

    def to_protocol(self):
        return {"status": self.status, "since": format_timestamp(self.since)}


@dataclass
class Station:
    id: str
    lat: float
    lon: float
    operator: str
    free_sockets: int | None  # None: the feed has no live status
    total_sockets: int
    fast: bool
    status_updated_at: datetime | None = None
    # Charging point ids the feed's lookup_status() can check one by one (feeds without bulk status).
    status_lookup_ids: tuple = ()
    points: tuple = ()  # Point per charging point, when the feed reports them

    def __post_init__(self):
        self.lat, self.lon = round(float(self.lat), 6), round(float(self.lon), 6)
        self.operator = (self.operator or "").strip() or UNKNOWN_OPERATOR
        if self.free_sockets is not None and not 0 <= self.free_sockets <= self.total_sockets:
            raise ValueError(f"{self.id}: free sockets {self.free_sockets} not within 0..{self.total_sockets}")

    def to_protocol(self):
        return {
            "id": self.id,
            "lat": self.lat,
            "lon": self.lon,
            "operator": self.operator,
            "freeSockets": self.free_sockets,
            "totalSockets": self.total_sockets,
            "fast": self.fast,
            "statusUpdatedAt": format_timestamp(self.status_updated_at),
            "statusOnRequest": bool(self.status_lookup_ids),
            **({"points": [point.to_protocol() for point in self.points]} if self.points else {}),
        }


def parse_timestamp(text):
    """ISO 8601 text from a feed (any offset, 'Z' allowed) -> aware UTC datetime, or None."""
    if not text:
        return None
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def format_timestamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None
