// Builds the HTML shown when a station is tapped.
import { distanceKm, formatDistance } from './geo.js';
import { escapeHtml } from './html.js';

/**
 * @param {import('./api.js').Station} station
 * @param {{lat: number, lon: number, name: string|null}|null} origin  where distance is measured from:
 *   a saved place (with name), the user's location (name null), or null if unknown
 * @param {import('./api.js').LiveStatus|null} live  stations with statusOnRequest: the lookup in progress or
 *   the last one (null before any)
 */
export function renderPopup(station, origin, live) {
  const { lat, lon } = station;
  const [state, label] = station.statusOnRequest ? liveBadge(station, live) : badge(station);
  const meta = [origin && describeDistance(station, origin), describeFreshness(station, live)];
  // "place" opens the pin (so it can be shared, e.g. to a car app); "route" starts directions.
  const place = `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
  const route = `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}`;

  return `
    <div class="popup-head">
      <strong>${escapeHtml(station.operator)}</strong>
      <span class="badge badge-${state}">${escapeHtml(label)}</span>
    </div>
    <p class="popup-meta">${escapeHtml(meta.filter(Boolean).join(' · '))}</p>
    <p class="popup-meta">${escapeHtml(describeBusy(station, live) ?? '')}</p>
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
      return ['few', `${live.checked} of ${total} checked, none free`];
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

function describeFreshness(station, live) {
  if (station.statusOnRequest) return live?.checkedAt && `checked ${formatAge(live.checkedAt)}`;
  // With nothing free, the last change also bounds how long everything has been busy (see describeBusy).
  if (station.freeSockets === 0 && !station.points) return null;
  return station.statusUpdatedAt && `updated ${formatAge(station.statusUpdatedAt)}`;
}

/**
 * How long sockets have been in use: per point where the feed reports it ("In use for 25 min · 3 h",
 * shortest first), otherwise, with nothing free, the time since the station last changed: every socket
 * has been taken at least that long. Out-of-order points are counted separately.
 */
function describeBusy(station, live) {
  const points = station.statusOnRequest ? live?.points : station.points;
  if (points) {
    const inUse = points.filter((p) => p.status === 'occupied' && p.since).map((p) => p.since).sort((a, b) => b - a);
    const broken = points.filter((p) => p.status === 'unavailable').length;
    return [
      inUse.length && `In use for ${inUse.map(formatDuration).join(' · ')}`,
      broken && `${broken} out of order`,
    ].filter(Boolean).join(' · ') || null;
  }
  if (station.freeSockets === 0 && station.statusUpdatedAt) {
    return `All busy, no change for ${formatDuration(station.statusUpdatedAt)}`;
  }
  return null;
}

function formatAge(date) {
  const duration = formatDuration(date);
  return duration === 'under a minute' ? 'just now' : `${duration} ago`;
}

function formatDuration(since) {
  const minutes = Math.round((Date.now() - since) / 60_000);
  if (minutes < 1) return 'under a minute';
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h`;
  return `${Math.round(minutes / 1440)} days`;
}
