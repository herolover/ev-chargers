// Builds the HTML shown when a station is tapped.
import { distanceKm, formatDistance } from './geo.js';
import { escapeHtml } from './html.js';
import { renderBusy } from './busyChart.js';

const POINT_ORDER = { free: 0, occupied: 1, unavailable: 2, unknown: 3, unchecked: 4 };
const POINT_LABEL = {
  free: 'Free', occupied: 'In use', unavailable: 'Out of order', unknown: 'No status', unchecked: 'Not checked',
};

/**
 * @param {import('./api.js').Station} station
 * @param {{lat: number, lon: number, name: string|null}|null} origin  where distance is measured from:
 *   a saved place (with name), the user's location (name null), or null if unknown
 * @param {import('./api.js').LiveStatus|null} live  stations with statusOnRequest: the lookup in progress or
 *   the last one (null before any)
 * @param {{stats: *, day: number}} busy  busy times (see busyChart.js renderBusy)
 */
export function renderPopup(station, origin, live, busy) {
  const { lat, lon } = station;
  const [state, label, loading] = station.statusOnRequest ? liveBadge(station, live) : badge(station);
  const meta = [origin && describeDistance(station, origin), describeFreshness(station, live)];
  const points = station.statusOnRequest ? withUnchecked(station, live) : station.points;
  // "place" opens the pin (so it can be shared, e.g. to a car app); "route" starts directions.
  const place = `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
  const route = `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}`;

  return `
    <div class="popup-head">
      <strong>${escapeHtml(station.operator)}</strong>
      <span class="badge badge-${state}">${loading ? '<span class="spinner" aria-hidden="true"></span>' : ''}${escapeHtml(label)}</span>
    </div>
    ${station.prices.length ? `<p class="popup-price">${escapeHtml(station.prices.slice(0, 3).map(formatPrice).join(' · '))}</p>` : ''}
    <p class="popup-meta">${escapeHtml(meta.filter(Boolean).join(' · '))}</p>
    ${points?.length ? renderPoints(points) : `<p class="popup-meta">${escapeHtml(describeAllBusy(station) ?? '')}</p>`}
    ${station.statusOnRequest ? '' : renderBusy(station.id, busy.stats, busy.day)}
    <div class="popup-actions">
      <a class="button" href="${place}" target="_blank" rel="noopener">Google Maps</a>
      <a class="button button-primary" href="${route}" target="_blank" rel="noopener">Route</a>
    </div>`;
}

function badge(station) {
  if (station.freeSockets === null) return ['unknown', 'No live status', false];
  return [station.freeSockets > 0 ? 'free' : 'busy', `${station.freeSockets}/${station.totalSockets} free`, false];
}

// The lookup stops at the first free charging point, so "free" often means "at least one".
function liveBadge(station, live) {
  const total = station.totalSockets;
  switch (live?.state) {
    case 'done':
      if (live.checked >= total) return [live.free > 0 ? 'free' : 'busy', `${live.free}/${total} free`, false];
      if (live.free > 0) return ['free', 'Free now', false];
      return ['few', `${live.checked} of ${total} checked, none free`, false];
    case 'failed':
      return ['unknown', 'Live status unavailable', false];
    case 'busy':
      return ['unknown', 'Too many lookups, try again soon', false];
    case 'queued':
      return ['unknown', live.ahead > 0 ? `Waiting, ${live.ahead} ahead` : 'Checking', true];
    case 'checking':
      return ['unknown', `Checking ${Math.min(live.checked + 1, total)} of ${total}`, true];
    default:
      return ['unknown', 'Checking', true];
  }
}

/**
 * One row per socket state, identical rows merged: "● In use · 6 h ×8". Free first, then in use
 * (most recently taken first), then out of order. The time is the socket's last update.
 *
 * Some operators (e.g. Tesla) update all sockets of a station at once, so every socket has the same time,
 * which says nothing about when each one was taken: then no durations, just when that update was.
 */
function renderPoints(points) {
  const timed = points.filter((p) => p.status !== 'unchecked');
  const times = new Set(timed.map((p) => p.since?.getTime()));
  const batched = timed.length > 1 && times.size === 1 && timed[0].since;
  const sorted = [...points].sort((a, b) =>
    POINT_ORDER[a.status] - POINT_ORDER[b.status] || (b.since ?? 0) - (a.since ?? 0));
  const rows = [];
  for (const point of sorted) {
    // Free and out-of-order sockets: how long doesn't matter much, group them all.
    const duration = point.status === 'occupied' && point.since && !batched ? formatDuration(point.since) : null;
    const previous = rows[rows.length - 1];
    if (previous && previous.status === point.status && previous.duration === duration) previous.count += 1;
    else rows.push({ status: point.status, duration, count: 1 });
  }
  const items = rows.map(({ status, duration, count }) => `
      <li class="point point-${status}">
        <span>${POINT_LABEL[status]}${duration ? ` · ${escapeHtml(duration)}` : ''}</span>
        ${count > 1 ? `<span class="point-count">×${count}</span>` : ''}
      </li>`);
  const note = batched
    ? `<p class="popup-meta">Operator updates all sockets at once, last ${formatAge(timed[0].since)}</p>`
    : '';
  return `<ul class="points">${items.join('')}</ul>${note}`;
}

// Live lookups stop at the first free socket (or after a few): list the rest as not checked.
function withUnchecked(station, live) {
  const checked = live?.points ?? [];
  const unchecked = Math.max(0, station.totalSockets - checked.length);
  return [...checked, ...Array.from({ length: unchecked }, () => ({ status: 'unchecked', since: null }))];
}

function describeDistance(station, origin) {
  const distance = formatDistance(distanceKm(origin, station));
  return origin.name ? `${distance} from ${origin.name}` : `${distance} away`;
}

function describeFreshness(station, live) {
  if (station.statusOnRequest) return live?.checkedAt && `checked ${formatAge(live.checkedAt)}`;
  if (station.points) return null; // each socket shows its own time
  // With nothing free, the last change also bounds how long everything has been busy (see describeAllBusy).
  if (station.freeSockets === 0) return null;
  return station.statusUpdatedAt && `updated ${formatAge(station.statusUpdatedAt)}`;
}

// Feeds with only a station-wide time: with nothing free and no change for X, every socket has been taken
// at least that long.
function describeAllBusy(station) {
  if (station.freeSockets !== 0 || !station.statusUpdatedAt) return null;
  return `All busy, no change for ${formatDuration(station.statusUpdatedAt)}`;
}

// "€0.42/kWh + €0.35 start + €1.20/h" (incl. VAT, without a subscription)
function formatPrice({ perKwh, perSession, perHour, currency }) {
  const money = (value) => (currency === 'EUR' ? `€${value.toFixed(2)}` : `${value.toFixed(2)} ${currency}`);
  return [
    perKwh && `${money(perKwh)}/kWh`,
    perSession && `${money(perSession)} start`,
    perHour && `${money(perHour)}/h`,
  ].filter(Boolean).join(' + ');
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
