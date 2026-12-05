"""The normalised station model and the JSON protocol served at /api/stations.

Every feed (see feeds/) converts its own format into `Station` objects; nothing downstream
(aggregator, HTTP layer, frontend) knows which feed a station came from.

Protocol (version 1):
{
  "version": 1,
  "generatedAt": "2026-12-05T12:30:00Z",          # when the server last refreshed the data
  "stations": [
    {
      "id": "NL-TCB-2FC5D8E2-...",                 # unique across all feeds
      "lat": 52.36043, "lon": 4.647108,            # WGS84
      "operator": "TotalEnergies",
      "freeSockets": 1,                            # sockets available right now
      "totalSockets": 2,                           # all sockets, incl. occupied or out of order
      "fast": false,                               # has DC / >= 50 kW charging
      "statusUpdatedAt": "2026-12-04T21:03:57Z"    # last status change, or null if unknown
    }
  ]
}
"""
from dataclasses import dataclass
from datetime import datetime, timezone

PROTOCOL_VERSION = 1
UNKNOWN_OPERATOR = "Unknown operator"


@dataclass
class Station:
    id: str
    lat: float
    lon: float
    operator: str
    free_sockets: int
    total_sockets: int
    fast: bool
    status_updated_at: datetime | None = None

    def __post_init__(self):
        self.lat, self.lon = round(float(self.lat), 6), round(float(self.lon), 6)
        self.operator = (self.operator or "").strip() or UNKNOWN_OPERATOR
        if not 0 <= self.free_sockets <= self.total_sockets:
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
        }


def payload(protocol_stations, generated_at):
    """The full /api/stations document. Takes stations already converted with Station.to_protocol()."""
    return {
        "version": PROTOCOL_VERSION,
        "generatedAt": format_timestamp(generated_at),
        "stations": protocol_stations,
    }


def parse_timestamp(text):
    """ISO 8601 text from a feed (any offset, 'Z' allowed) -> aware UTC datetime, or None."""
    if not text:
        return None
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def format_timestamp(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None
