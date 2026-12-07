// Builds the HTML shown when a station is tapped.
import { distanceKm, formatDistance } from './geo.js';
import { escapeHtml } from './html.js';

/**
 * @param {import('./api.js').Station} station
 * @param {{lat: number, lon: number, name: string|null}|null} origin  where distance is measured from:
 *   a saved place (with name), the user's location (name null), or null if unknown
 * @param {import('./api.js').LiveStatus|undefined} live  for stations with statusOnRequest
 */
export function renderPopup(station, origin, live) {
  const { lat, lon } = station;
  const [state, label] = station.statusOnRequest ? liveBadge(station, live) : badge(station);
  const updated = station.statusOnRequest ? live?.statusUpdatedAt : station.statusUpdatedAt;
  const meta = [
    origin && describeDistance(station, origin),
    updated && `updated ${formatAge(updated)}`,
  ].filter(Boolean).join(' · ');
  // "place" opens the pin (so it can be shared, e.g. to a car app); "route" starts directions.
  const place = `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
  const route = `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}`;

  return `
    <div class="popup-head">
      <strong>${escapeHtml(station.operator)}</strong>
      <span class="badge badge-${state}">${escapeHtml(label)}</span>
    </div>
    <p class="popup-meta">${escapeHtml(meta)}</p>
    <div class="popup-actions">
      <a class="button" href="${place}" target="_blank" rel="noopener">Google Maps</a>
      <a class="button button-primary" href="${route}" target="_blank" rel="noopener">Route</a>
    </div>`;
}

function badge(station) {
  return [station.freeSockets > 0 ? 'free' : 'busy', `${station.freeSockets}/${station.totalSockets} free`];
}

// The lookup stops at the first free charging point, so "free" often means "at least one".
function liveBadge(station, live) {
  const total = station.totalSockets;
  switch (live?.state) {
    case 'done':
      if (live.checked >= total) return [live.free > 0 ? 'free' : 'busy', `${live.free}/${total} free`];
      if (live.free > 0) return ['free', 'Free now'];
      return ['busy', `${live.checked} of ${total} checked, none free`];
    case 'failed':
      return ['unknown', 'Live status unavailable'];
    case 'busy':
      return ['unknown', 'Too many lookups, try again soon'];
    case 'queued':
      if (live.ahead > 0) return ['unknown', `Waiting (${live.ahead} ahead)…`];
      return ['unknown', 'Checking…'];
    case 'checking':
      return ['unknown', `Checking (${live.checked}/${total})…`];
    default:
      return ['unknown', 'Checking…'];
  }
}

function describeDistance(station, origin) {
  const distance = formatDistance(distanceKm(origin, station));
  return origin.name ? `${distance} from ${origin.name}` : `${distance} away`;
}

function formatAge(date) {
  const minutes = Math.round((Date.now() - date) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 1440)} days ago`;
}
