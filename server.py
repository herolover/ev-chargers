"""Serves the web app and relays the NDW charger feed.

NDW sends no CORS headers, so the browser cannot fetch the feed directly.
This relay is the only server-side code; it uses the standard library only.

Run: python3 server.py         -> http://localhost:8000
     python3 server.py --lan   -> https://<your-ip>:8000 for phones on your Wi-Fi

Settings (flags or environment variables):
  --host / HOST                        interface to listen on (default 127.0.0.1)
  --port / PORT                        port (default 8000)
  --refresh / REFRESH_SECONDS          how often to download the feed from NDW (default 300)
"""
import argparse
import os
import socket
import ssl
import subprocess
import threading
import time
import urllib.request
from email.utils import formatdate
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FEED_URL = "https://opendata.ndw.nu/charging_point_locations.geojson.gz"
ROOT = Path(__file__).parent
WEB_DIR = ROOT / "web"
CACHE_DIR = ROOT / ".cache"
CACHE_FILE = CACHE_DIR / "chargers.geojson.gz"
RETRY_SECONDS = 30


class FeedCache:
    """Keeps the gzipped feed on disk and refreshes it in the background.

    If a download fails, the last good copy keeps being served.
    """

    def __init__(self, url, path, interval):
        self.url, self.path, self.interval = url, path, interval

    def start(self):
        threading.Thread(target=self._refresh_forever, daemon=True).start()

    def read(self):
        """Returns (gzipped body, download time). Raises OSError if nothing is cached yet."""
        mtime = self.path.stat().st_mtime
        return self.path.read_bytes(), mtime

    def _age(self):
        return time.time() - self.path.stat().st_mtime if self.path.exists() else float("inf")

    def _refresh_forever(self):
        while True:
            if self._age() >= self.interval:
                try:
                    self._download()
                except OSError as err:
                    print(f"Feed download failed: {err}", flush=True)
            time.sleep(max(RETRY_SECONDS, self.interval - self._age()))

    def _download(self):
        with urllib.request.urlopen(self.url, timeout=60) as res:
            body = res.read()
        self.path.parent.mkdir(exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(self.path)  # atomic: readers never see a half-written file


class Handler(SimpleHTTPRequestHandler):
    feed = None  # FeedCache, set in main()

    def do_GET(self):
        if self.path == "/api/chargers":
            self.send_feed()
        else:
            super().do_GET()

    def send_feed(self):
        try:
            body, mtime = self.feed.read()
        except OSError:
            self.send_error(503, "Charger data not downloaded yet, try again shortly")
            return
        etag = f'"{int(mtime)}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)  # client already has this version: skip the 4.5 MB
            self.send_header("ETag", etag)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/geo+json")
        self.send_header("Content-Encoding", "gzip")  # browser decompresses for us
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")  # always revalidate via ETag
        self.send_header("ETag", etag)
        self.send_header("X-Data-Modified", formatdate(mtime, usegmt=True))
        self.end_headers()
        self.wfile.write(body)


def lan_ip():
    """This machine's address on the local network (no packets are sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("192.0.2.1", 80))
        return sock.getsockname()[0]


def self_signed_cert(ip):
    """Creates (once per IP) a self-signed certificate; phones need HTTPS for geolocation."""
    cert, key = CACHE_DIR / f"cert-{ip}.pem", CACHE_DIR / f"key-{ip}.pem"
    if not cert.exists():
        CACHE_DIR.mkdir(exist_ok=True)
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "365",
             "-keyout", key, "-out", cert, "-subj", "/CN=ev-chargers",
             "-addext", f"subjectAltName=IP:{ip},DNS:localhost",
             "-addext", "extendedKeyUsage=serverAuth"],
            check=True, capture_output=True,
        )
    return cert, key


def main():
    env = os.environ.get
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=env("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(env("PORT", 8000)))
    parser.add_argument("--refresh", type=int, default=int(env("REFRESH_SECONDS", 300)),
                        help="seconds between feed downloads")
    parser.add_argument("--lan", action="store_true", help="serve HTTPS on your local network")
    args = parser.parse_args()

    Handler.feed = FeedCache(FEED_URL, CACHE_FILE, args.refresh)
    Handler.feed.start()

    host = "0.0.0.0" if args.lan else args.host
    server = ThreadingHTTPServer((host, args.port), partial(Handler, directory=WEB_DIR))
    if args.lan:
        ip = lan_ip()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*self_signed_cert(ip))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        print(f"Open https://{ip}:{args.port} on your phone (accept the certificate warning once)", flush=True)
    else:
        print(f"Serving on http://{host}:{args.port}, refreshing data every {args.refresh}s", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
