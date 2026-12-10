"""How busy each station usually is, per weekday and hour: a running histogram in SQLite (data/stats.db).

Every refresh samples each station with a live status into its bucket for the current local weekday and hour
(7 x 24 = 168 buckets per station). A bucket keeps:
  samples   how many samples it holds
  in_use    sum of the share of sockets in use (occupied / (free + occupied); out-of-order ones don't count)
  full      how many samples had no free socket
Older data fades: the first write to a bucket each week multiplies it by DECAY ** weeks since its last write,
which halves a week's weight every HALF_LIFE_WEEKS, so the histogram follows the last 1-3 months.
Storage is fixed: ~210 MB for ~75k stations, whatever the uptime.

Answer for GET /api/stations/<id>/busy:
{"samples": 812.4, "since": "2026-12-10",            # weighted samples in total; when collection started
 "buckets": [[samples, inUse, full], ...]}           # 168 = weekday (0 = Monday) * 24 + hour; sums, not averages
"""
import sqlite3
import threading
from datetime import datetime

from .model import FREE, OCCUPIED

HALF_LIFE_WEEKS = 4
DECAY = 0.5 ** (1 / HALF_LIFE_WEEKS)
BUCKETS = 7 * 24

SCHEMA = """
CREATE TABLE IF NOT EXISTS stations (id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE);
-- (bucket, station) order: one refresh writes one bucket for every station, i.e. one contiguous range.
CREATE TABLE IF NOT EXISTS busy (
  bucket INTEGER NOT NULL, station INTEGER NOT NULL,
  samples REAL NOT NULL, in_use REAL NOT NULL, full REAL NOT NULL,
  PRIMARY KEY (bucket, station)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS bucket_weeks (bucket INTEGER PRIMARY KEY, week INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class BusyStats:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()  # one writer (the refresh thread); readers use their own connections
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")  # readers don't block the writer
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('since', ?)", (datetime.now().strftime("%Y-%m-%d"),))
        self._ids = None  # station key -> id, loaded on first record()

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def record(self, protocol_stations, local_now):
        """Adds one sample per station with a live status to the bucket for local_now (a naive local datetime)."""
        bucket = local_now.weekday() * 24 + local_now.hour
        week = local_now.toordinal() // 7
        samples = [(s["id"], *sample) for s in protocol_stations if (sample := _sample(s))]
        with self._lock, self._connect() as db:
            if self._ids is None:
                self._ids = dict(db.execute("SELECT key, id FROM stations"))
            new = [(key,) for key, *_ in samples if key not in self._ids]
            if new:
                db.executemany("INSERT OR IGNORE INTO stations (key) VALUES (?)", new)
                self._ids = dict(db.execute("SELECT key, id FROM stations"))
            self._age(db, bucket, week)
            db.executemany(
                """INSERT INTO busy VALUES (?, ?, 1, ?, ?)
                   ON CONFLICT (bucket, station) DO UPDATE SET
                     samples = samples + 1, in_use = in_use + excluded.in_use, full = full + excluded.full""",
                ((bucket, self._ids[key], in_use, full) for key, in_use, full in samples),
            )
        return len(samples)

    def _age(self, db, bucket, week):
        row = db.execute("SELECT week FROM bucket_weeks WHERE bucket = ?", (bucket,)).fetchone()
        if row and row[0] < week:
            factor = DECAY ** (week - row[0])
            db.execute("UPDATE busy SET samples = samples * ?, in_use = in_use * ?, full = full * ? WHERE bucket = ?",
                       (factor, factor, factor, bucket))
        db.execute("INSERT OR REPLACE INTO bucket_weeks VALUES (?, ?)", (bucket, week))

    def histogram(self, station_key):
        """-> the API answer (see module doc), or None if the station has no samples."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT bucket, samples, in_use, full FROM busy JOIN stations ON stations.id = busy.station"
                " WHERE stations.key = ?", (station_key,)).fetchall()
            since = db.execute("SELECT value FROM meta WHERE key = 'since'").fetchone()[0]
        if not rows:
            return None
        buckets = [[0, 0, 0] for _ in range(BUCKETS)]
        for bucket, samples, in_use, full in rows:
            buckets[bucket] = [round(samples, 2), round(in_use, 2), round(full, 2)]
        return {"samples": round(sum(b[0] for b in buckets), 1), "since": since, "buckets": buckets}


def _sample(station):
    """-> (share of sockets in use, 1 if none free else 0), or None without a usable live status."""
    free = station.get("freeSockets")
    if free is None:
        return None
    points = station.get("points")
    if points:
        free = sum(p["status"] == FREE for p in points)
        working = free + sum(p["status"] == OCCUPIED for p in points)
    else:  # feeds with counts only: everything not free counts as in use
        working = station["totalSockets"]
    if working == 0:
        return None  # all out of order or unknown: nothing to learn about demand
    return (working - free) / working, int(free == 0)
