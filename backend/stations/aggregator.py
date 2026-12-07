"""Refreshes all feeds in the background and combines them into one in-memory Snapshot.

Each feed's last good result is kept in its own file (already in protocol form),
so one failing feed never removes the others, or its own previous data, from the map,
and a restart serves the cached data straight away.
"""
import json
import os
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone

from .viewport import Snapshot


class Aggregator:
    def __init__(self, feeds, cache_dir, interval):
        self.feeds, self.cache_dir, self.interval = feeds, cache_dir, interval
        self.snapshot = None  # Snapshot; replaced as a whole on refresh, so readers never see a partial one

    def start(self):
        if any(self._feed_file(feed).exists() for feed in self.feeds):
            self._combine(generated_at=datetime.fromtimestamp(self._newest_feed_mtime(), timezone.utc))
        threading.Thread(target=self._refresh_forever, daemon=True).start()

    def _newest_feed_mtime(self):
        mtimes = [self._feed_file(f).stat().st_mtime for f in self.feeds if self._feed_file(f).exists()]
        return max(mtimes, default=0)

    def _refresh_forever(self):
        # After a restart the data on disk may still be fresh: don't re-download early.
        time.sleep(max(0, self.interval - (time.time() - self._newest_feed_mtime())))
        while True:
            try:
                self._refresh()
            except Exception:  # e.g. disk full: log it and try again next round, never stop refreshing
                print(f"Refresh failed:\n{traceback.format_exc()}", flush=True)
            # Wait the full interval even after failures, so an outage never turns into rapid retries.
            time.sleep(self.interval)

    def _refresh(self):
        self.cache_dir.mkdir(exist_ok=True)
        refreshed = [feed for feed in self.feeds if self._refresh_feed(feed)]
        if refreshed:
            self._combine(generated_at=datetime.now(timezone.utc))

    def _refresh_feed(self, feed):
        try:
            stations = feed.fetch()
        except Exception:  # a broken feed must not stop the others
            print(f"Feed {feed.NAME} failed:\n{traceback.format_exc()}", flush=True)
            return False
        protocol_stations = [station.to_protocol() for station in stations]
        _write_atomic(self._feed_file(feed), json.dumps(protocol_stations).encode())
        print(f"Feed {feed.NAME}: {len(stations)} stations", flush=True)
        return True

    def _combine(self, generated_at):
        stations = []
        for feed in self.feeds:
            path = self._feed_file(feed)
            if path.exists():
                stations += json.loads(path.read_bytes())
        self.snapshot = Snapshot(stations, generated_at)

    def _feed_file(self, feed):
        return self.cache_dir / f"feed-{feed.NAME}.json"


def _write_atomic(path, data):
    # A unique temp file per write, then an atomic rename: readers never see a half-written file.
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
