# EV Chargers NL

Map of every public EV charger in the Netherlands, showing how many sockets are free right now.

## Run locally

```
python3 server.py         # http://localhost:8000
python3 server.py --lan   # HTTPS on your Wi-Fi, for testing on a phone
```

No dependencies besides Python 3 and a browser. With `--lan`, the server prints an address like
`https://192.168.1.100:8000`. The certificate is self-signed, so the phone warns you once: accept the warning.
Phones only allow geolocation over HTTPS.

Settings: `--refresh` / `REFRESH_SECONDS` (how often charger data is downloaded, default 300),
`--port` / `PORT`, `--host` / `HOST`.

## How it works

- **Data:** [NDW open data](https://opendata.ndw.nu/) `charging_point_locations.geojson.gz`. This is the national
  AFIR feed: every station, its operator, and the number of available sockets. NDW regenerates it about every minute.
- **`server.py`:** serves `web/` and relays the feed at `/api/chargers`. NDW sends no CORS headers, so the browser
  can't fetch the feed itself. The server downloads the feed into `.cache/` in the background every `REFRESH_SECONDS`.
  If a download fails, the last copy keeps being served. Responses carry an ETag, so clients re-download only
  when the data has changed.
- **`web/`:** a static page using Leaflet and OpenStreetMap tiles, with no build step.
  - `js/api.js`: fetches the feed and turns it into station objects
  - `js/map.js`: map, clustered markers, user location dot
  - `js/popup.js`: station popup (free count, distance, last update, Google Maps / Route)
  - `js/geo.js`: geolocation and distance
  - `js/main.js`: wires it together: filters, location, polling every 60 s

## Release and deploy

Every push to `main` makes GitHub Actions (`.github/workflows/release.yml`) build a multi-arch image (amd64 and
arm64) and push it to `ghcr.io/<owner>/ev-chargers` with the tags `latest` and `sha-<commit>`.

On the homelab (one-time setup): copy `deploy/docker-compose.yml` to `~/docker-compose/ev-chargers/`. Fill in your
GitHub owner and Caddy's Docker network. Add `deploy/Caddyfile.snippet` to the Caddyfile. Then, for each release:

```
docker compose pull && docker compose up -d
```

If the GHCR package is private, first log in on the homelab once:
`docker login ghcr.io` with a GitHub token that has the `read:packages` scope.

## Reading the map

- Pins show `free/total` sockets. Green means at least one is free, red means none are. ⚡ marks DC fast charging.
- Clusters show the number of free sockets inside them. Red means none, amber means under 25 %, green means more.
- "Updated" in a popup is the last status change the operator reported. A long time can be normal for a street
  charger, but not for a busy fast-charging hub.

## Known limits

- "Not available" includes out-of-order sockets as well as occupied ones.
- Some operators (e.g. Tesla, Equans) update NDW rarely, so their availability can be hours or days old.
- Prices aren't shown yet. Most operators don't publish tariffs in the NDW feed.
