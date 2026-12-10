"""Serves the web app, the combined charger data and the signed-in user's places.

Routes:
  GET    /api/stations          chargers in a map area (public; see stations/viewport.py)
  GET    /api/stations/<id>/status   live status for stations without one (public; see stations/live_status.py)
  GET    /api/stations/<id>/busy     how busy it usually is per weekday and hour (public; see stations/busy_stats.py)
  GET    /api/me                {"authEnabled": bool, "user": {email, name} | null}
  GET    /api/places            the user's places              (signed in)
  POST   /api/places            add  {name, lat, lon}          (signed in)
  PATCH  /api/places/<id>       change {name?, lat?, lon?}     (signed in)
  DELETE /api/places/<id>       remove                         (signed in)
  GET    /auth/login            -> Google sign-in
  GET    /auth/callback         <- Google sign-in result
  POST   /auth/logout
  everything else: static files from frontend/

Run: python3 backend/server.py         -> http://localhost:8000
     python3 backend/server.py --lan   -> https://<your-ip>:8000 for phones on your Wi-Fi (no sign-in)

Settings (flags or environment variables):
  --host / HOST                  interface to listen on (default 127.0.0.1)
  --port / PORT                  port (default 8000)
  --refresh / REFRESH_SECONDS    how often to refresh the charger data (default 600)
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   Google OAuth client; sign-in is disabled when unset
  PUBLIC_URL                     the site's address, for Google's redirect (default http://localhost:<port>)
  ALLOWED_EMAILS                 optional comma-separated list of who may sign in (default: anyone)
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import socket
import secrets
import ssl
import subprocess
import sys
import threading
from functools import partial
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote

from accounts.auth import SESSION_SECONDS, AuthError, GoogleAuth
from accounts.db import Database
from accounts.places import InvalidPlace, PlacesRepo
from ratelimit import RateLimiter
from stations import feeds
from stations.aggregator import Aggregator
from stations.busy_stats import BusyStats
from stations.live_status import StatusChecker
from stations.viewport import InvalidView, parse_query

ROOT = Path(__file__).resolve().parent.parent  # project root (runtime folders live here)
WEB_DIR = ROOT / "frontend"
CACHE_DIR = ROOT / ".cache"  # downloaded data: safe to delete
DATA_DIR = ROOT / "data"  # user data (accounts, places): keep and back up
SESSION_COOKIE = "session"
LOGIN_COOKIE = "login"  # holds the sign-in state for the few minutes a Google sign-in takes
MAX_JSON_BYTES = 4096
PLACE_PATH = re.compile(r"^/api/places/(\d+)$")
STATUS_PATH = re.compile(r"^/api/stations/([^/]+)/status$")
BUSY_PATH = re.compile(r"^/api/stations/([^/]+)/busy$")
VERSIONED_PATH = re.compile(r"^/v/([0-9a-f]+)(/.*)$")
BOOT_ID = secrets.token_hex(4)  # in ETags: a restart (maybe a new version) never reuses cached answers

# ---- Abuse protection (everything is per client IP) ----
MAX_CONCURRENT_REQUESTS = 64  # more than this at once: extra connections are closed straight away
REQUEST_TIMEOUT_SECONDS = 30  # a connection that stalls this long is dropped (slow-loris)
REQUESTS = RateLimiter(burst=120, per_second=2)  # any request; a page load is ~10, a map pan 1
LOGINS = RateLimiter(burst=10, per_second=1 / 60)  # sign-in steps: each callback calls Google
LOOKUPS = RateLimiter(burst=5, per_second=1 / 60)  # new live-status lookups (each costs ~1 min of a slow API)

SECURITY_HEADERS = {
    "Content-Security-Policy": "; ".join([
        "default-src 'self'",
        "script-src 'self' https://cdnjs.cloudflare.com",
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com",  # Leaflet sets inline styles
        "img-src 'self' data: https://tile.openstreetmap.org https://cdnjs.cloudflare.com",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
    ]),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",  # OSM tiles require a Referer (tile usage policy)
    "Strict-Transport-Security": "max-age=31536000",
}


class Handler(SimpleHTTPRequestHandler):
    # Set in main()
    stations = None  # Aggregator
    status_checker = None  # StatusChecker
    busy_stats = None  # BusyStats
    frontend_version = ""  # hash of the frontend files, in their URLs (see send_index)
    auth = None  # GoogleAuth, or None when sign-in isn't configured
    places = None  # PlacesRepo
    secure_cookies = False

    server_version = "ev-chargers"  # don't advertise the Python version
    sys_version = ""
    timeout = REQUEST_TIMEOUT_SECONDS

    def parse_request(self):
        """Runs before every route: refuses clients over their request budget."""
        if not super().parse_request():
            return False
        if not REQUESTS.allow(self.client_ip()):
            self.too_many_requests(REQUESTS)
            return False
        return True

    # ---- Routing -------------------------------------------------------------

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/api/stations":
            self.send_stations(query)
        elif STATUS_PATH.match(path):
            self.send_live_status(unquote(STATUS_PATH.match(path)[1]))
        elif BUSY_PATH.match(path):
            histogram = self.busy_stats.histogram(unquote(BUSY_PATH.match(path)[1]))
            self.send_json(200, histogram) if histogram else self.send_json(404, {"error": "No data for this station yet"})
        elif path == "/api/me":
            user = self.current_user()
            self.send_json(200, {"authEnabled": self.auth is not None, "user": user and _public(user)})
        elif path == "/api/places":
            self.with_user(lambda user: self.send_json(200, self.places.list(user["id"])))
        elif path in ("/auth/login", "/auth/callback") and not LOGINS.allow(self.client_ip()):
            self.too_many_requests(LOGINS)
        elif path == "/auth/login":
            self.login()
        elif path == "/auth/callback":
            self.login_callback(query)
        elif path in ("/", "/index.html"):
            self.send_index()
        else:
            self.send_static(path, query)

    def do_POST(self):
        if self.path == "/api/places":
            self.with_user(lambda user: self.send_json(201, self.places.create(user["id"], self.read_json())), write=True)
        elif self.path == "/auth/logout":
            self.logout()
        else:
            self.send_error(404)

    def do_PATCH(self):
        match = PLACE_PATH.match(self.path)
        if not match:
            return self.send_error(404)
        place_id = int(match[1])

        def update(user):
            place = self.places.update(user["id"], place_id, self.read_json())
            self.send_json(200, place) if place else self.send_json(404, {"error": "No such place"})

        self.with_user(update, write=True)

    def do_DELETE(self):
        match = PLACE_PATH.match(self.path)
        if not match:
            return self.send_error(404)
        place_id = int(match[1])

        def delete(user):
            self.send_response(204 if self.places.delete(user["id"], place_id) else 404)
            self.end_headers()

        self.with_user(delete)

    # ---- Charger data -------------------------------------------------------------

    def send_stations(self, query_string):
        snapshot = self.stations.snapshot
        if snapshot is None:
            return self.send_error(503, "Charger data not downloaded yet, try again shortly")
        try:
            query = parse_query(parse_qs(query_string))
        except InvalidView as err:
            return self.send_error(400, str(err))
        # Same server run + same data version + same area = same answer: let the browser revalidate for free.
        key = f"{BOOT_ID}|{snapshot.generated_at}|{self.status_checker.version}|{sorted(query.items())}"
        etag = '"' + hashlib.sha256(key.encode()).hexdigest()[:16] + '"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            return self.end_headers()
        document = snapshot.view(query)
        if "stations" in document:
            document["stations"] = self.status_checker.annotate(document["stations"])  # recent live lookups
        body = json.dumps(document, separators=(",", ":")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, compresslevel=5)
            self.send_header("Content-Encoding", "gzip")  # browser decompresses for us
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")  # always revalidate via ETag
        self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(body)

    def send_live_status(self, station_id):
        snapshot = self.stations.snapshot
        lookup = snapshot and snapshot.lookups.get(station_id)
        if not lookup:
            return self.send_json(404, {"error": "No live status for this station"})
        client = self.client_ip()
        self.send_json(200, self.status_checker.status(station_id, lookup, may_queue=lambda: LOOKUPS.allow(client)))

    # ---- Frontend files ---------------------------------------------------------

    def send_index(self):
        """index.html, with its scripts and styles under /v/<frontend version>/. Module imports are relative,
        so every file of a release gets URLs of its own: a browser can never mix files of two releases."""
        prefix = f"/v/{self.frontend_version}/"
        html = (WEB_DIR / "index.html").read_text()
        body = html.replace('src="js/', f'src="{prefix}js/').replace('href="style.css"', f'href="{prefix}style.css"').encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")  # always check for a new release
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, path, query):
        versioned = VERSIONED_PATH.match(path)
        if versioned:
            self.path = versioned[2] + (f"?{query}" if query else "")
        # Versioned URLs of the current release never change: cache them for good. Anything else: revalidate.
        current = versioned and versioned[1] == self.frontend_version
        self.static_cache_control = "public, max-age=31536000, immutable" if current else "no-cache"
        super().do_GET()

    # ---- Sign-in ------------------------------------------------------------------

    def login(self):
        if self.auth is None:
            return self.send_error(404, "Sign-in isn't configured on this server")
        url, login_state = self.auth.start_login()
        self.redirect(url, cookies=[self.cookie(LOGIN_COOKIE, login_state, max_age=600)])

    def login_callback(self, query):
        if self.auth is None:
            return self.send_error(404, "Sign-in isn't configured on this server")
        try:
            token = self.auth.finish_login(query, self.cookies().get(LOGIN_COOKIE))
        except AuthError as err:
            return self.send_error(400, str(err))
        self.redirect("/", cookies=[
            self.cookie(LOGIN_COOKIE, "", max_age=0),
            self.cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS),
        ])

    def logout(self):
        if self.auth:
            self.auth.end_session(self.cookies().get(SESSION_COOKIE))
        self.send_response(204)
        self.send_header("Set-Cookie", self.cookie(SESSION_COOKIE, "", max_age=0))
        self.end_headers()

    def current_user(self):
        return self.auth and self.auth.user_for_session(self.cookies().get(SESSION_COOKIE))

    def with_user(self, action, write=False):
        """Runs action(user) for a signed-in user; handles auth, CSRF and validation errors.

        Writes must be JSON: a form on another site can't send that, which blocks CSRF
        on top of the SameSite cookie.
        """
        if write and self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.send_json(415, {"error": "Expected JSON"})
        user = self.current_user()
        if not user:
            return self.send_json(401, {"error": "Please sign in"})
        try:
            action(user)
        except InvalidPlace as err:
            self.send_json(400, {"error": str(err)})

    # ---- HTTP helpers ---------------------------------------------------------------

    def client_ip(self):
        # Behind Caddy the socket peer is Caddy; it puts the real client last in X-Forwarded-For.
        # Only Caddy can reach the container (no published ports), so the header can be trusted.
        forwarded = self.headers.get("X-Forwarded-For") if self.headers else None
        return forwarded.split(",")[-1].strip() if forwarded else self.client_address[0]

    def too_many_requests(self, limiter):
        self.send_response(429)
        self.send_header("Retry-After", str(limiter.retry_after(self.client_ip())))
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()

    def end_headers(self):
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        if getattr(self, "static_cache_control", None):
            self.send_header("Cache-Control", self.static_cache_control)
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)  # never show folder contents
        return None

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_JSON_BYTES:
            raise InvalidPlace("request too large")
        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except ValueError as err:
            raise InvalidPlace("invalid JSON") from err
        if not isinstance(value, dict):
            raise InvalidPlace("expected a JSON object")
        return value

    def send_json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  # personal data: never cache
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location, cookies=()):
        self.send_response(302)
        self.send_header("Location", location)
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def cookies(self):
        jar = SimpleCookie(self.headers.get("Cookie", ""))
        return {name: morsel.value for name, morsel in jar.items()}

    def cookie(self, name, value, max_age):
        # HttpOnly: invisible to page scripts. SameSite=Lax: not sent with cross-site requests.
        secure = "; Secure" if self.secure_cookies else ""
        return f"{name}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}"

    def log_message(self, format, *args):
        # Drop query strings from access logs: the sign-in callback carries a one-time code.
        super().log_message(format, *(re.sub(r"\?\S*", "", arg) if isinstance(arg, str) else arg for arg in args))


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """A thread per connection, but never more than MAX_CONCURRENT_REQUESTS at once."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.slots = threading.BoundedSemaphore(MAX_CONCURRENT_REQUESTS)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)  # overloaded: drop instead of queueing without limit
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return  # the browser gave up on the request (e.g. the map moved on): nothing to log
        super().handle_error(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def frontend_version():
    """Changes whenever any frontend file changes."""
    digest = hashlib.sha256()
    for path in sorted(WEB_DIR.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(WEB_DIR).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()[:12]


def _public(user):
    return {"email": user["email"], "name": user["name"]}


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

    Handler.busy_stats = BusyStats(DATA_DIR / "stats.db")
    Handler.stations = Aggregator(feeds.ALL, CACHE_DIR, args.refresh, busy_stats=Handler.busy_stats)
    Handler.stations.start()
    Handler.status_checker = StatusChecker(feeds.BY_NAME)
    Handler.status_checker.start()
    Handler.frontend_version = frontend_version()

    db = Database(DATA_DIR / "app.db")
    Handler.places = PlacesRepo(db)
    public_url = env("PUBLIC_URL", f"http://localhost:{args.port}")
    Handler.secure_cookies = public_url.startswith("https://")
    if env("GOOGLE_CLIENT_ID") and env("GOOGLE_CLIENT_SECRET"):
        allowed = env("ALLOWED_EMAILS", "").split(",")
        Handler.auth = GoogleAuth(db, env("GOOGLE_CLIENT_ID"), env("GOOGLE_CLIENT_SECRET"), public_url, allowed)

    host = "0.0.0.0" if args.lan else args.host
    server = BoundedThreadingHTTPServer((host, args.port), partial(Handler, directory=WEB_DIR))
    if args.lan:
        ip = lan_ip()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*self_signed_cert(ip))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        print(f"Open https://{ip}:{args.port} on your phone (accept the certificate warning once)", flush=True)
    else:
        print(f"Serving on http://{host}:{args.port}, refreshing data every {args.refresh}s", flush=True)
    print(f"Sign-in: {'enabled, redirect URI ' + Handler.auth.redirect_uri if Handler.auth else 'disabled'}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
