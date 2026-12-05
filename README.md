# EV Chargers NL + LU

Map of every public EV charger in the Netherlands and Luxembourg, showing how many sockets are free right now.

## Run locally

```
python3 server.py         # http://localhost:8000
python3 server.py --lan   # HTTPS on your Wi-Fi, for testing on a phone
```

No dependencies besides Python 3 and a browser. With `--lan`, the server prints an address like
`https://192.168.1.100:8000`. The certificate is self-signed, so the phone warns you once: accept the warning.
Phones only allow geolocation over HTTPS.

Settings: `--refresh` / `REFRESH_SECONDS` (how often the sources are downloaded, default 600),
`--port` / `PORT`, `--host` / `HOST`.

## How it works

```
sources/ndw.py           NL  NDW (national access point)  GeoJSON  ┐
sources/chargy.py        LU  Chargy network               KML      ├─> model.Station ─> aggregator ─> /api/stations ─> web/js/api.js
sources/eco_movement.py  LU  Eco-Movement (national AP)   DATEX II ┘
```

- **`model.py`**: the single normalised format. It defines `Station` (with its rules: `0 ≤ free ≤ total`,
  UTC timestamps) and the versioned JSON protocol served at `/api/stations`. Nothing after this point knows which
  source a station came from.
- **`sources/`**: one adapter per feed. Each has `NAME` and `fetch() -> list[Station]`. To add a source,
  write a module and add it to `sources.ALL`.
- **`aggregator.py`**: refreshes all sources in the background every `REFRESH_SECONDS` and combines them into
  one gzipped document. Each source's last good result is cached on its own, so a failing source keeps its
  previous data and never affects the others.
- **`db.py`**: SQLite database (`data/app.db`) with users, sessions and places.
- **`auth.py`**: Google sign-in (OpenID Connect with PKCE) and login sessions.
- **`places_repo.py`**: each user's saved places, with validation and a 50-place limit.
- **`server.py`**: HTTP routing only. Its docstring lists all routes. Responses carry an ETag, so clients re-download only
  when the data has changed.
- **`web/`**: a static page using Leaflet and OpenStreetMap tiles, with no build step.
  - `js/api.js`: the only code that reads the protocol; turns it into `Station` objects
  - `js/map.js`: map, clustered markers, user location dot
  - `js/popup.js`: station popup (free count, distance, last update, Google Maps / Route)
  - `js/geo.js`: geolocation and distance
  - `js/account.js`: who is signed in; sign out
  - `js/places.js`: API client for the user's places (nothing is stored in the browser)
  - `js/placesBar.js`: the bottom bar (Me, places, +) and the place marker popup
  - `js/html.js`: HTML escaping
  - `js/main.js`: wires it together: filters, places, distance origin, location, polling every 60 s

The sources are published as open data with no stated rate limits. One download per source every 10 minutes
(144 a day) is far below any reasonable fair use. NDW itself regenerates its file every minute.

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

## Reading the map

- Pins show `free/total` sockets. Green means at least one is free, red means none are. ⚡ marks DC fast charging.
- Clusters show the number of free sockets inside them. Red means none, amber means under 25 %, green means more.
- The bottom bar switches where distances are measured from: **Me** (live location) or a saved place
  ("350 m from Work"). When signed in: **+** then a tap on the map adds a place. Drag a place's marker to move
  it, or tap it to remove it. The round initial is your account (tap to sign out).
- "Updated" in a popup is the last status change the operator reported. A long time can be normal for a street
  charger, but not for a busy fast-charging hub.

## Known limits

- "Not available" includes out-of-order sockets as well as occupied ones.
- Some operators (e.g. Tesla, Equans) update NDW rarely, so their availability can be hours or days old.
- Chargy publishes no status timestamps, so its popups show no "updated" time.
- Prices aren't shown yet. Most operators don't publish tariffs in the NDW feed.
