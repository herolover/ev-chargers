"""Refreshes all feeds in the background and combines them into one gzipped protocol document.

Each feed's last good result is kept in its own file (already in protocol form),
so one failing feed never removes the others, or its own previous data, from the map.
"""
import gzip
import json
import os
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone

from . import model


class Aggregator:
    def __init__(self, feeds, cache_dir, interval):
        self.feeds, self.cache_dir, self.interval = feeds, cache_dir, interval
        self.output = cache_dir / "stations.json.gz"
        self._loaded = (None, None)  # (body, mtime): one shared in-memory copy for all requests

    def start(self):
        threading.Thread(target=self._refresh_forever, daemon=True).start()

    def read(self):
        """Returns (gzipped protocol document, file mtime). Raises OSError if not built yet."""
        mtime = self.output.stat().st_mtime
        body, loaded_mtime = self._loaded
        if loaded_mtime != mtime:  # reload only after a refresh, not on every request
            body = self.output.read_bytes()
            self._loaded = (body, mtime)
        return body, mtime

    def _age(self):
        return time.time() - self.output.stat().st_mtime if self.output.exists() else float("inf")

    def _refresh_forever(self):
        # After a restart the data on disk may still be fresh: don't re-download early.
        time.sleep(max(0, self.interval - self._age()))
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
            self._combine()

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

    def _combine(self):
        stations = []
        for feed in self.feeds:
            path = self._feed_file(feed)
            if path.exists():
                stations += json.loads(path.read_bytes())
        document = model.payload(stations, generated_at=datetime.now(timezone.utc))
        body = json.dumps(document, separators=(",", ":")).encode()
        _write_atomic(self.output, gzip.compress(body))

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
