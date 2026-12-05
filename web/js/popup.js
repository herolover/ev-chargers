// Builds the HTML shown when a station is tapped.
import { distanceKm, formatDistance } from './geo.js';

export function renderPopup(station, position) {
  const { lat, lon } = station;
  const meta = [
    position && `${formatDistance(distanceKm(position, station))} away`,
    station.statusUpdatedAt && `updated ${formatAge(station.statusUpdatedAt)}`,
  ].filter(Boolean).join(' · ');
  // "place" opens the pin (so it can be shared, e.g. to a car app); "route" starts directions.
  const place = `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
  const route = `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}`;

  return `
    <div class="popup-head">
      <strong>${escape(station.operator)}</strong>
      <span class="badge badge-${station.freeSockets > 0 ? 'free' : 'busy'}">${station.freeSockets}/${station.totalSockets} free</span>
    </div>
    <p class="popup-meta">${meta}</p>
    <div class="popup-actions">
      <a class="button" href="${place}" target="_blank" rel="noopener">Google Maps</a>
      <a class="button button-primary" href="${route}" target="_blank" rel="noopener">Route</a>
    </div>`;
}

function formatAge(date) {
  const minutes = Math.round((Date.now() - date) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 1440)} days ago`;
}

function escape(text) {
  return String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}
