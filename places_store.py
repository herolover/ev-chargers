"""Server-side storage for the user's saved places, shared across their devices.

Single-user by design: there is exactly one places file, and it can only be read
or written with the secret SYNC_KEY. Nobody can create new storage, and every
write replaces the same small, validated file, so the disk can't be filled.
"""
import hmac
import json

MAX_BODY_BYTES = 16 * 1024
MAX_PLACES = 50
MAX_NAME_LENGTH = 40
MAX_ID_LENGTH = 40


class InvalidPlaces(ValueError):
    pass


class PlacesStore:
    def __init__(self, path, sync_key):
        self.path, self.sync_key = path, sync_key

    def authorized(self, key):
        return bool(key) and hmac.compare_digest(key.encode(), self.sync_key.encode())

    def read(self):
        """Returns the stored places as JSON bytes (an empty list if nothing was saved yet)."""
        return self.path.read_bytes() if self.path.exists() else b"[]"

    def write(self, body):
        """Validates the JSON body and stores it. Raises InvalidPlaces if it isn't a valid place list."""
        places = validate(body)
        self.path.parent.mkdir(exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(places))
        tmp.replace(self.path)


def validate(body):
    """Parses and checks a place list; returns it with only the known fields kept."""
    try:
        places = json.loads(body)
    except ValueError as err:
        raise InvalidPlaces("not JSON") from err
    if not isinstance(places, list) or len(places) > MAX_PLACES:
        raise InvalidPlaces(f"expected a list of at most {MAX_PLACES} places")
    return [_validate_place(place) for place in places]


def _validate_place(place):
    if not isinstance(place, dict):
        raise InvalidPlaces("each place must be an object")
    id_, name, lat, lon = (place.get(k) for k in ("id", "name", "lat", "lon"))
    if not (isinstance(id_, str) and 0 < len(id_) <= MAX_ID_LENGTH):
        raise InvalidPlaces("invalid id")
    if not (isinstance(name, str) and 0 < len(name.strip()) <= MAX_NAME_LENGTH):
        raise InvalidPlaces(f"name must be 1-{MAX_NAME_LENGTH} characters")
    if not (_number(lat) and -90 <= lat <= 90 and _number(lon) and -180 <= lon <= 180):
        raise InvalidPlaces("invalid coordinates")
    return {"id": id_, "name": name.strip(), "lat": lat, "lon": lon}


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)
