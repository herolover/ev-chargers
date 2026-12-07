"""Live status, on request, for stations whose feed has no bulk status (e.g. feeds/eco_movement_be.py).

Opening such a station asks for its status. One background worker checks its charging points one at a
time (the feed paces its own requests to stay within the API's limits) and stops at the first free one,
because "is anything free?" is the question. Results are kept for a few minutes and shared by everyone.

Answer for GET /api/stations/<id>/status:
{
  "state": "queued" | "checking" | "done" | "failed" | "busy",   # busy: too many lookups waiting, try later
  "ahead": 2,                        # queued: lookups before this one
  "checked": 3, "total": 4,          # charging points checked so far / at the station
  "free": 1,                         # free among those checked
  "statusUpdatedAt": "2026-12-07T19:50:02Z" | null   # latest status change among those checked
}
"""
import threading
import time
import traceback
from collections import deque

from .model import format_timestamp

MAX_CHECKS = 6  # charging points per lookup: ~1 minute at one request per 10 s
FRESH_SECONDS = 180  # reuse a finished lookup this long (the API also allows only 2 per minute per point)
MAX_WAITING = 10  # lookups queued at once; more are refused, so the wait stays a few minutes at most


class StatusChecker:
    def __init__(self, feeds_by_name):
        self.feeds = feeds_by_name
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._queue = deque()  # (station id, lookup)
        self._results = {}  # station id -> result dict (see module doc) + "_finished" time

    def start(self):
        threading.Thread(target=self._work_forever, daemon=True).start()

    def status(self, station_id, lookup, may_queue):
        """lookup: {"feed": name, "ids": [...]} from the snapshot. may_queue(): the caller's rate limit,
        asked only when a new lookup would be queued (polling an existing one is free)."""
        with self._lock:
            result = self._results.get(station_id)
            finished = result and result.get("_finished")
            if result and (not finished or time.time() - finished < FRESH_SECONDS):
                return self._public(station_id, result)
            if len(self._queue) >= MAX_WAITING or not may_queue():
                return {"state": "busy"}
            self._forget_old()
            result = {"state": "queued", "checked": 0, "total": len(lookup["ids"]), "free": 0, "statusUpdatedAt": None}
            self._results[station_id] = result
            self._queue.append((station_id, lookup))
            self._wake.notify()
            return self._public(station_id, result)

    def _public(self, station_id, result):
        public = {key: value for key, value in result.items() if not key.startswith("_")}
        if result["state"] == "queued":
            public["ahead"] = next((i for i, (sid, _) in enumerate(self._queue) if sid == station_id), 0)
        return public

    def _forget_old(self):
        now = time.time()
        for station_id in [sid for sid, r in self._results.items() if r.get("_finished") and now - r["_finished"] >= FRESH_SECONDS]:
            del self._results[station_id]

    def _work_forever(self):
        while True:
            with self._lock:
                while not self._queue:
                    self._wake.wait()
                station_id, lookup = self._queue.popleft()
                result = self._results[station_id]
                result["state"] = "checking"
            state = self._check(lookup, result)
            with self._lock:
                result["state"] = state
                result["_finished"] = time.time()

    def _check(self, lookup, result):
        """Checks the station's points one by one (updating result as it goes); returns the final state."""
        feed = self.feeds.get(lookup["feed"])
        if feed is None:
            return "failed"
        latest = None
        for point_id in lookup["ids"][:MAX_CHECKS]:
            try:
                available, updated = feed.lookup_status(point_id)
            except Exception:
                print(f"Status lookup {point_id} failed:\n{traceback.format_exc()}", flush=True)
                return "failed" if result["checked"] == 0 else "done"
            if updated and (latest is None or updated > latest):
                latest = updated
            with self._lock:
                result["checked"] += 1
                result["free"] += int(available)
                result["statusUpdatedAt"] = format_timestamp(latest)
            if available:
                break
        return "done"
