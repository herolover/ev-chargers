"""Helpers shared by the feed adapters."""
import gzip
import threading
import time
import urllib.request

TIMEOUT_SECONDS = 60
FAST_KW = 50  # sockets at or above this power count as fast charging


def download(url, headers=None):
    return fetch_url(url, headers)[0]


def fetch_url(url, headers=None):
    """GET -> (body, response headers). Raises urllib.error.HTTPError for error statuses."""
    request = urllib.request.Request(url, headers={
        "User-Agent": "ev-chargers-map",
        "Accept-Encoding": "gzip",  # some feeds are 10+ MB of JSON per request
        **(headers or {}),
    })
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as res:
        body = res.read()
        if res.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return body, res.headers


class Pacer:
    """Spaces out all requests to one API, from any thread: at most one every `interval` seconds."""

    def __init__(self, interval):
        self.interval = interval
        self._lock = threading.Lock()
        self._next = 0.0  # monotonic time of the next allowed request

    def wait(self):
        """Blocks until the next request is allowed, and reserves that slot."""
        with self._lock:  # held while sleeping: callers go one at a time
            # Re-check after sleeping: a 429 seen meanwhile may have pushed the next slot back.
            while (delay := self._next - time.monotonic()) > 0:
                time.sleep(delay)
            self._next = time.monotonic() + self.interval

    def back_off(self, seconds):
        """The API said slow down (429): send nothing for `seconds`."""
        self._next = max(self._next, time.monotonic() + seconds)


def local_name(tag):
    """XML tag without its namespace: '{http://...}status' -> 'status'."""
    return tag.rsplit("}", 1)[-1]
