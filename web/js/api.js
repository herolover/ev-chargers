// Loads the NDW charger feed and turns it into plain station objects.

const FEED_URL = '/api/chargers';

export async function fetchStations() {
  // 'no-cache' revalidates with the server's ETag: unchanged data costs a tiny 304, not a re-download.
  const res = await fetch(FEED_URL, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`Feed request failed (${res.status})`);
  const geojson = await res.json();
  const modified = res.headers.get('X-Data-Modified');
  return {
    stations: geojson.features.map(toStation).filter((s) => s.total > 0),
    updatedAt: modified ? new Date(modified) : new Date(),
  };
}

function toStation(feature) {
  const { properties: p, geometry } = feature;
  const [lon, lat] = geometry.coordinates;
  const sockets = p.availabilities;
  return {
    id: feature.id,
    lat,
    lon,
    operator: p.operator_name?.trim() || 'Unknown operator',
    free: sum(sockets, 'available'),
    total: sum(sockets, 'total'),
    fast: sockets.some((s) => s.power_type === 'DC'),
    updatedAt: p.last_updated ? new Date(p.last_updated) : null, // last status change reported by the operator
  };
}

const sum = (items, key) => items.reduce((acc, item) => acc + item[key], 0);
