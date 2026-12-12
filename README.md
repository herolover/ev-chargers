# EV Chargers NL + BE + LU

Map of every public EV charger in the Netherlands, Belgium and Luxembourg, showing how many sockets are free
right now. (Belgium: live status on request, see *Belgium* below.)

## Run locally

```
python3 backend/server.py         # http://localhost:8000
python3 backend/server.py --lan   # HTTPS on your Wi-Fi, for testing on a phone
```

No dependencies besides Python 3 and a browser. With `--lan`, the server prints an address like
`https://192.168.1.100:8000`. The certificate is self-signed, so the phone warns you once: accept the warning.
Phones only allow geolocation over HTTPS.

Settings: `--refresh` / `REFRESH_SECONDS` (how often the feeds are downloaded, default 600),
`--port` / `PORT`, `--host` / `HOST`, `ECO_MOVEMENT_BE_TOKEN` (Belgium; without it Belgium is left out).
Sign-in settings are under *Accounts and places* below. Secrets go in a `.env` file (git-ignored); locally:
`set -a; . ./.env; set +a; python3 backend/server.py`.

## Project layout

```
backend/                  Python, standard library only
  server.py               HTTP routes and startup (the docstring lists every route)
  ratelimit.py            per-client rate limiting
  stations/               charger availability
    feeds/                one adapter per external charging-data feed
      ndw.py              NL  NDW (national access point)  OCPI JSON, streamed (180 MB uncompressed) + tariffs
      ocpi_tariffs.py         OCPI tariffs -> the ad-hoc price right now
      chargy.py           LU  Chargy network               KML
      eco_movement_lu.py  LU  Eco-Movement (national AP)  DATEX II XML, public token, bulk status
      eco_movement_be.py  BE  Eco-Movement (national AP)  DATEX II JSON, needs a token, status on request
    model.py              the normalised Station
    aggregator.py         refreshes the feeds and combines them into an in-memory snapshot
    viewport.py           the /api/stations protocol: stations, or clusters, in a map area
    live_status.py        live status on request, for feeds without bulk status (Belgium)
    busy_stats.py         how busy each station usually is, per weekday and hour (data/stats.db)
  accounts/               users, sign-in, saved places
    db.py                 SQLite schema and connections (data/app.db)
    auth.py               Google sign-in and login sessions
    places.py             each user's saved places
frontend/                 static site (Leaflet + OpenStreetMap, no build step)
  index.html, style.css
  js/                     one module per concern (see below)
deploy/                   homelab compose file and Caddy snippet
.cache/  data/            runtime only, not in git: downloaded feeds / user database
```

## How it works

```
feeds/ndw.py  feeds/chargy.py  feeds/eco_movement_lu.py  feeds/eco_movement_be.py ─> Station ─> aggregator ─> /api/stations ─> js/api.js
```

- **`stations/model.py`**: the single normalised format. It defines `Station` with its rules
  (`0 ≤ free ≤ total`, UTC timestamps). Nothing after this point knows which feed a station came from.
- **`stations/feeds/`**: one adapter per feed. Each has `NAME` and `fetch() -> list[Station]`. To add a feed,
  write a module and add it to `feeds.ALL`.
- **`ratelimit.py`**: per-client token buckets (see *Abuse protection*).
- **`stations/aggregator.py`**: refreshes all feeds in the background every `REFRESH_SECONDS` and combines them
  into one in-memory snapshot. Each feed's last good result is cached on disk on its own, so a failing feed keeps
  its previous data and never affects the others, and a restart serves the cached data straight away.
- **`stations/viewport.py`**: the versioned protocol served at `/api/stations?bbox=…&zoom=…`. The browser asks
  only for the area on screen plus a margin. Up to 4,000 matching stations come back individually; above that
  the area is summed up in grid clusters (about one per 80×80 screen pixels), so the whole country is under 1 KB
  and a city view at street level about 90 KB. The free/fast filters run on the server.
- **`accounts/`**: Google sign-in, sessions and per-user places in SQLite (see *Accounts and places*).
- **Frontend caching:** `index.html` is always revalidated and points to `/v/<hash of the frontend files>/…`;
  module imports are relative, so each release's files get URLs of their own and are cached for good. A browser
  can never run a mix of two releases. `js/errors.js` shows startup failures in the status pill.
- **`server.py`**: HTTP routing only. Station responses are gzipped and carry an ETag, so asking again for the same
  area costs a tiny `304` until the data changes.
- **`frontend/js/`**:
  - `api.js`: the only code that reads the stations protocol; turns it into `Station` and `Cluster` objects
  - `map.js`: map, station markers or server clusters, place markers, user location dot; asks for new data when
    the view leaves the loaded area (or the zoom changes while showing clusters)
  - `popup.js`: station popup (free count, distance, last update, Google Maps / Route)
  - `geo.js`: geolocation and distance
  - `account.js`: who is signed in; sign out
  - `places.js`: API client for the user's places (nothing is stored in the browser)
  - `placesBar.js`: the bottom bar (Me, places, +, account) and the place marker popup
  - `html.js`: HTML escaping
  - `main.js`: wires it together: filters, account, places, distance origin, location, polling every 60 s

The NL and LU feeds are published as open data with no stated rate limits. One download per feed every
10 minutes (144 a day) is far below any reasonable fair use. NDW itself regenerates its file every minute.
NDW's OCPI file (16 MB compressed) is used rather than its summary GeoJSON (4.5 MB): it has each charging
point's own status and last update. It's read one location at a time (`iter_json_array`), so parsing it takes
~90 MB instead of over 1 GB.

### Belgium

The Belgian access point (Eco-Movement, token from support@eco-movement.com) serves ~17,000 sites but live
status only one charging point at a time, at most one request per 10 s per IP: a full pass over Belgium's
~70,000 points would take over a week. So:

- Locations are downloaded once a day (~18 pages, ~3 minutes) and Belgian stations show grey `?/N` pins.
- Opening one asks the server for its live status (`/api/stations/<id>/status`). One background worker checks
  its charging points one at a time and stops at the first free one ("Free now"), or after 6 (~1 minute).
  Results stay in memory for 15 minutes and colour the pin for everyone (`1+/4` green: at least one free;
  `0?/8` amber: the points checked were busy, not all were checked). Opening a station re-checks it once its
  result is 3 minutes old. At most 10 lookups wait at once; each IP may start 5, then 1 a minute.
- Every request to the API, locations and statuses alike, goes through one pacer (one request per 11 s,
  longer after a `429`), so we stay inside Eco-Movement's limits whatever visitors do.
- "Free only" hides Belgian stations, since their status isn't known until opened.

## Release and deploy

Every push to `main` makes GitHub Actions (`.github/workflows/release.yml`) build a multi-arch image (amd64 and
arm64) and push it to `ghcr.io/<owner>/ev-chargers` with the tags `latest` and `sha-<commit>`.

On the homelab, `deploy/compose.yaml` lives in `~/docker-compose/ev-chargers/`, and the block in
`deploy/Caddyfile.snippet` is in `~/docker-compose/caddy/Caddyfile`. Caddy reaches the container over the shared
`web` network. To release:

```
cd ~/docker-compose/ev-chargers && sudo docker compose pull && sudo docker compose up -d
```

## Accounts and places

Signing in with Google gives each person their own saved places, stored on the server in `data/app.db`
(SQLite) and available on every device they sign in on. Every edit is saved straight away. The map itself stays
public; signing in is only needed for places.

Setup (once):
1. In the [Google Cloud console](https://console.cloud.google.com/), create a project, then the OAuth consent
   screen (External). Then create an **OAuth client ID** of type *Web application* with these authorized redirect URIs:
   `https://ev.homelab.herolover.dev/auth/callback` (and `http://localhost:8000/auth/callback` for local dev).
2. Put the settings in `.env` next to the compose file (never in git):
   ```
   GOOGLE_CLIENT_ID=…apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=…
   PUBLIC_URL=https://ev.homelab.herolover.dev
   ALLOWED_EMAILS=you@gmail.com,partner@gmail.com   # optional; empty = any Google account
   ```
Without `GOOGLE_CLIENT_ID`, sign-in is off and the map works without places.

Security:
- **Sign-in:** authorization code flow with PKCE and a `state` check. The ID token is fetched directly from
  Google and its issuer, audience, expiry and verified email are checked.
- **Sessions:** random 256-bit tokens in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS), valid
  180 days. The database stores only their SHA-256 hashes.
- **Forged requests (CSRF):** writes must be JSON, which other sites' forms can't send.
- **Per-user data:** every query is scoped to the signed-in user.
- **Disk:** at most 50 places per user and 4 KB per request. `ALLOWED_EMAILS` limits who can create an
  account at all.
- **Logs:** access logs drop query strings, so the one-time sign-in code isn't logged.

## Abuse protection

The site is public, so the server limits how much any one client can cost it (`backend/ratelimit.py`,
the limits are at the top of `backend/server.py`):

- **Per IP:** 120 requests burst, then 2/s (a map pan is at most one request). Sign-in steps: 10 burst, then 1/min. Over the limit → `429` with
  `Retry-After`. The client IP comes from Caddy's `X-Forwarded-For`; the container publishes no ports, so only
  Caddy can reach it.
- **Concurrency:** at most 64 requests at once (extra connections are closed), 30 s socket timeout.
- **Memory and CPU:** one in-memory snapshot shared by all requests, indexed by longitude. The largest possible
  area query takes about 0.2 s; the server limits the number of clusters it builds whatever bbox/zoom it gets.
- **Headers:** Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, HSTS, `strict-origin-when-cross-origin` referrers (OSM tiles need one), a generic `Server` header,
  and no directory listings. CDN scripts carry integrity hashes.
- **Container** (`deploy/compose.yaml`): memory, CPU and process limits, read-only filesystem, no capabilities.

These limits stop single sources of junk traffic. A distributed flood (many IPs) has to be stopped before it
reaches your connection, e.g. by putting the site behind Cloudflare's proxy.

## Reading the map

- Pins show `free/total` sockets. Green means at least one is free, red means none are. ⚡ marks DC fast charging.
- Clusters (zoomed out) show the number of free sockets inside them; tap one to zoom in. Grey pins and clusters
  have no live status (Belgium): open a station to look it up. Red means none, amber means under 25 %, green means more.
- The bottom bar switches where distances are measured from: **Me** (live location) or a saved place
  ("350 m from Work"). When signed in: **+** then a tap on the map adds a place. Hold a place's marker (~½ s) until
  it turns blue, then drag it to move it (a plain drag pans the map); tap it to remove it. The round initial is your account (tap to sign out).
- Sockets: where the feed reports each charging point (NL, Belgium after a lookup, Eco-Movement Luxembourg),
  the popup lists them, one row per state with identical rows merged: "Free ×2", "In use · 13 min",
  "In use · 6 h ×8", "Out of order", "No status" (the operator sends none; a station with no status at all is a
  grey `?/N` pin). The time is the socket's last update, in practice its last status change. Chargy reports no
  times. A spinner in the badge means a live lookup is running; sockets it hasn't reached (or skipped after
  finding a free one) are listed as "Not checked".
- Prices in a popup are ad-hoc (no subscription), incl. VAT, for a session started now: "€0.42/kWh + €0.35
  start + €1.20/h". Time-of-day, date and weekday rules are applied at every refresh; fees that only start later
  in a session (e.g. idle fees after 2 hours) and parking fees are left out. Feeds that state a VAT rate publish
  prices without VAT, so it's added (NDW: Fastned 0.6364 + 21% = €0.77); prices without a rate are shown as
  published. One line per distinct tariff at the station (e.g. AC and DC), cheapest first.
- **Busy times** (in the popup, fetched when it opens; not part of the map data): a row of weekdays showing how busy each
  is (tap one to select it; today by default, marked with a dot) and the selected day by hour (current hour highlighted). Every refresh samples each NL/LU station
  into one of 168 weekday-hour buckets in `data/stats.db` (~210 MB, fixed size). Older weeks fade with a 4-week
  half-life, so it reflects roughly the last 1-3 months. Belgium has none (no bulk status). It needs a few weeks
  of collecting to be reliable; collection starts when the server does.
- "Updated" in a popup is the last status change the operator reported. A long time can be normal for a street
  charger, but not for a busy fast-charging hub.

## Known limits

- The pin's free count treats out-of-order sockets as not free; the popup tells them apart from occupied ones.
- Some operators (e.g. Tesla, Equans) update NDW rarely, so their availability can be hours or days old.
- Chargy publishes no status timestamps, so its popups show no "updated" time.
- Prices cover what operators publish: NL ~75% of stations (TotalEnergies publishes for ~1% of its connectors,
  Ubitricity none), BE ~50%, Eco-Movement LU ~85%, Chargy none.
