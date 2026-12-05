"""Helpers shared by the source adapters."""
import urllib.request

TIMEOUT_SECONDS = 60
FAST_KW = 50  # sockets at or above this power count as fast charging


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "ev-chargers-map"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as res:
        return res.read()


def local_name(tag):
    """XML tag without its namespace: '{http://...}status' -> 'status'."""
    return tag.rsplit("}", 1)[-1]
