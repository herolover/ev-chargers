"""Live status, on request, for stations whose feed has no bulk status (e.g. feeds/eco_movement_be.py).

Opening such a station asks for its status. One background worker checks its charging points one at a
time (the feed paces its own requests to stay within the API's limits) and stops at the first free one,
because "is anything free?" is the question. Finished lookups are kept in memory for 15 minutes: they colour
the station's pin for everyone (see annotate()), and opening it again re-checks once the result is 3 minutes old.

A lookup (GET /api/stations/<id>/status, and "live" on stations in /api/stations):
{
  "state": "queued" | "checking" | "done" | "failed" | "busy",   # busy: too many lookups waiting, try later
  "ahead": 2,                        # queued: lookups before this one
  "checked": 3, "total": 4,          # charging points checked so far / at the station
  "free": 1,                         # free among those checked
  "points": [{"free": false, "since": "2026-12-07T19:50:02Z"}],   # the checked points; since: last change
  "checkedAt": "2026-12-07T21:40:00Z"                            # done: when the lookup finished
}
"""
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timezone

from .model import format_timestamp

MAX_CHECKS = 6  # charging points per lookup: ~1 minute at one request per 10 s
RECHECK_SECONDS = 180  # opening a station looks it up again once its result is this old
KEEP_SECONDS = 15 * 60  # finished results colour pins this long
MAX_WAITING = 10  # lookups queued at once; more are refused, so the wait stays a few minutes at most


class StatusChecker:
    def __init__(self, feeds_by_name):
        self.feeds = feeds_by_name
        self.version = 0  # bumped when a lookup finishes: part of the /api/stations ETag
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._queue = deque()  # (station id, lookup)
        self._running = {}  # station id -> lookup in progress (queued or checking)
        self._finished = {}  # station id -> (monotonic finish time, last finished lookup, done or failed)

    def start(self):
        threading.Thread(target=self._work_forever, daemon=True).start()

    def status(self, station_id, lookup, may_queue):
        """lookup: {"feed": name, "ids": [...]} from the snapshot. may_queue(): the caller's rate limit,
        asked only when a new lookup would be queued (following an existing one is free)."""
        with self._lock:
            if station_id in self._running:
                return self._public(station_id, self._running[station_id])
            last = self._last(station_id, max_age=KEEP_SECONDS)
            if last and time.monotonic() - self._finished[station_id][0] < RECHECK_SECONDS:
                return last
            if len(self._queue) >= MAX_WAITING or not may_queue():
                return last or {"state": "busy"}
            result = {"state": "queued", "checked": 0, "total": len(lookup["ids"]), "free": 0, "points": []}
            self._running[station_id] = result
            self._queue.append((station_id, lookup))
            self._wake.notify()
            return self._public(station_id, result)

    def annotate(self, stations):
        """Adds "live" (the last finished lookup) to protocol stations that have a recent one."""
        with self._lock:
            if not self._finished:
                return stations
            return [
                {**s, "live": last} if s.get("statusOnRequest") and (last := self._last(s["id"], KEEP_SECONDS))
                and last["state"] == "done" else s
                for s in stations
            ]

    def _last(self, station_id, max_age):
        entry = self._finished.get(station_id)
        return entry[1] if entry and time.monotonic() - entry[0] < max_age else None

    def _public(self, station_id, result):
        public = dict(result, points=list(result["points"]))
        if result["state"] == "queued":
            public["ahead"] = next((i for i, (sid, _) in enumerate(self._queue) if sid == station_id), 0)
        return public

    def _work_forever(self):
        while True:
            with self._lock:
                while not self._queue:
                    self._wake.wait()
                station_id, lookup = self._queue.popleft()
                result = self._running[station_id]
                result["state"] = "checking"
            state = self._check(lookup, result)
            with self._lock:
                result["state"] = state
                result["checkedAt"] = format_timestamp(datetime.now(timezone.utc))
                del self._running[station_id]
                now = time.monotonic()
                self._finished = {sid: e for sid, e in self._finished.items() if now - e[0] < KEEP_SECONDS}
                # Failed lookups are kept too, so they aren't retried before RECHECK_SECONDS.
                self._finished[station_id] = (now, self._public(station_id, result))
                self.version += 1

    def _check(self, lookup, result):
        """Checks the station's points one by one (updating result as it goes); returns the final state."""
        feed = self.feeds.get(lookup["feed"])
        if feed is None:
            return "failed"
        for point_id in lookup["ids"][:MAX_CHECKS]:
            try:
                available, since = feed.lookup_status(point_id)
            except Exception:
                print(f"Status lookup {point_id} failed:\n{traceback.format_exc()}", flush=True)
                return "failed" if result["checked"] == 0 else "done"
            with self._lock:
                result["checked"] += 1
                result["free"] += int(available)
                result["points"].append({"free": available, "since": format_timestamp(since)})
            if available:
                break
        return "done"
