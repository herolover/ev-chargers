"""Refreshes all sources in the background and combines them into one gzipped protocol document.

Each source's last good result is kept in its own file (already in protocol form),
so one failing source never removes the others, or its own previous data, from the map.
"""
import gzip
import json
import threading
import time
import traceback
from datetime import datetime, timezone

import model


class Aggregator:
    def __init__(self, sources, cache_dir, interval):
        self.sources, self.cache_dir, self.interval = sources, cache_dir, interval
        self.output = cache_dir / "stations.json.gz"

    def start(self):
        threading.Thread(target=self._refresh_forever, daemon=True).start()

    def read(self):
        """Returns (gzipped protocol document, file mtime). Raises OSError if not built yet."""
        mtime = self.output.stat().st_mtime
        return self.output.read_bytes(), mtime

    def _age(self):
        return time.time() - self.output.stat().st_mtime if self.output.exists() else float("inf")

    def _refresh_forever(self):
        # After a restart the data on disk may still be fresh: don't re-download early.
        time.sleep(max(0, self.interval - self._age()))
        while True:
            self._refresh()
            # Wait the full interval even after failures, so an outage never turns into rapid retries.
            time.sleep(self.interval)

    def _refresh(self):
        self.cache_dir.mkdir(exist_ok=True)
        refreshed = [source for source in self.sources if self._refresh_source(source)]
        if refreshed:
            self._combine()

    def _refresh_source(self, source):
        try:
            stations = source.fetch()
        except Exception:  # a broken source must not stop the others
            print(f"Source {source.NAME} failed:\n{traceback.format_exc()}", flush=True)
            return False
        protocol_stations = [station.to_protocol() for station in stations]
        _write_atomic(self._source_file(source), json.dumps(protocol_stations).encode())
        print(f"Source {source.NAME}: {len(stations)} stations", flush=True)
        return True

    def _combine(self):
        stations = []
        for source in self.sources:
            path = self._source_file(source)
            if path.exists():
                stations += json.loads(path.read_bytes())
        document = model.payload(stations, generated_at=datetime.now(timezone.utc))
        body = json.dumps(document, separators=(",", ":")).encode()
        _write_atomic(self.output, gzip.compress(body))

    def _source_file(self, source):
        return self.cache_dir / f"source-{source.NAME}.json"


def _write_atomic(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)  # readers never see a half-written file
