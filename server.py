"""Serves the web app, the combined charger data (/api/stations) and synced places (/api/places).

The sources (see sources/) come in different formats and most send no CORS headers,
so the server fetches and normalises them; the browser gets one compact file.
Standard library only.

Run: python3 server.py         -> http://localhost:8000
     python3 server.py --lan   -> https://<your-ip>:8000 for phones on your Wi-Fi

Settings (flags or environment variables):
  --host / HOST                        interface to listen on (default 127.0.0.1)
  --port / PORT                        port (default 8000)
  --refresh / REFRESH_SECONDS          how often to refresh the charger data (default 600)
  SYNC_KEY                             secret code for syncing saved places between devices;
                                       place sync is disabled when unset
"""
import argparse
import os
import socket
import ssl
import subprocess
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import sources
from aggregator import Aggregator
from places_store import MAX_BODY_BYTES, InvalidPlaces, PlacesStore

ROOT = Path(__file__).parent
WEB_DIR = ROOT / "web"
CACHE_DIR = ROOT / ".cache"  # downloaded data: safe to delete
DATA_DIR = ROOT / "data"  # user data (synced places): keep


class Handler(SimpleHTTPRequestHandler):
    data = None  # Aggregator, set in main()
    places = None  # PlacesStore, or None when place sync is disabled

    def do_GET(self):
        if self.path == "/api/stations":
            self.send_stations()
        elif self.path == "/api/places":
            self.handle_places(write=False)
        else:
            super().do_GET()

    def do_PUT(self):
        if self.path == "/api/places":
            self.handle_places(write=True)
        else:
            self.send_error(405)

    def handle_places(self, write):
        if self.places is None:
            self.send_error(404, "Place sync is not enabled on this server")
            return
        if not self.places.authorized(self.bearer_token()):
            self.send_error(401, "Wrong or missing sync code")
            return
        if write:
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > MAX_BODY_BYTES:
                    self.send_error(413, "Too many places")
                    return
                self.places.write(self.rfile.read(length))
            except (ValueError, InvalidPlaces) as err:
                self.send_error(400, f"Invalid places: {err}")
                return
        body = self.places.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  # personal data: never cache
        self.end_headers()
        self.wfile.write(body)

    def bearer_token(self):
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        return token if scheme == "Bearer" else ""

    def send_stations(self):
        try:
            body, mtime = self.data.read()
        except OSError:
            self.send_error(503, "Charger data not downloaded yet, try again shortly")
            return
        etag = f'"{int(mtime)}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)  # client already has this version: skip the download
            self.send_header("ETag", etag)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")  # browser decompresses for us
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")  # always revalidate via ETag
        self.send_header("ETag", etag)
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
    parser.add_argument("--refresh", type=int, default=int(env("REFRESH_SECONDS", 600)),
                        help="seconds between data refreshes")
    parser.add_argument("--lan", action="store_true", help="serve HTTPS on your local network")
    args = parser.parse_args()

    Handler.data = Aggregator(sources.ALL, CACHE_DIR, args.refresh)
    Handler.data.start()
    if env("SYNC_KEY"):
        Handler.places = PlacesStore(DATA_DIR / "places.json", env("SYNC_KEY"))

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
