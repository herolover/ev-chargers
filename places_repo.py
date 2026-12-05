"""Saved places, per user, with validation. Every query is scoped to one user id."""
import time

MAX_PLACES_PER_USER = 50
MAX_NAME_LENGTH = 40


class InvalidPlace(ValueError):
    pass


class PlacesRepo:
    def __init__(self, db):
        self.db = db

    def list(self, user_id):
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT id, name, lat, lon FROM places WHERE user_id = ? ORDER BY created_at, id", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def create(self, user_id, fields):
        name, lat, lon = _name(fields.get("name")), *_position(fields)
        with self.db.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM places WHERE user_id = ?", (user_id,)).fetchone()[0]
            if count >= MAX_PLACES_PER_USER:
                raise InvalidPlace(f"you can save at most {MAX_PLACES_PER_USER} places")
            cursor = conn.execute(
                "INSERT INTO places (user_id, name, lat, lon, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, name, lat, lon, int(time.time())),
            )
        return {"id": cursor.lastrowid, "name": name, "lat": lat, "lon": lon}

    def update(self, user_id, place_id, fields):
        """Changes name and/or position. Returns the place, or None if the user has no such place."""
        changes = {}
        if "name" in fields:
            changes["name"] = _name(fields["name"])
        if "lat" in fields or "lon" in fields:
            changes["lat"], changes["lon"] = _position(fields)
        with self.db.connect() as conn:
            if changes:
                assignments = ", ".join(f"{column} = ?" for column in changes)  # columns are fixed above
                conn.execute(
                    f"UPDATE places SET {assignments} WHERE id = ? AND user_id = ?",
                    (*changes.values(), place_id, user_id),
                )
            row = conn.execute(
                "SELECT id, name, lat, lon FROM places WHERE id = ? AND user_id = ?", (place_id, user_id)
            ).fetchone()
        return dict(row) if row else None

    def delete(self, user_id, place_id):
        """Returns whether a place was deleted."""
        with self.db.connect() as conn:
            cursor = conn.execute("DELETE FROM places WHERE id = ? AND user_id = ?", (place_id, user_id))
        return cursor.rowcount > 0


def _name(value):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= MAX_NAME_LENGTH:
        raise InvalidPlace(f"name must be 1-{MAX_NAME_LENGTH} characters")
    return value.strip()


def _position(fields):
    lat, lon = fields.get("lat"), fields.get("lon")
    if not (_number(lat) and -90 <= lat <= 90 and _number(lon) and -180 <= lon <= 180):
        raise InvalidPlace("invalid coordinates")
    return round(lat, 6), round(lon, 6)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)
