// "Busy times" in a station popup: a row of weekdays (how busy each is; tap to select) and the selected day by hour.
import { escapeHtml } from './html.js';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const MIN_SAMPLES = 3; // per bar: fewer is noise, shown as "no data"

/** Monday = 0, like the server's buckets. */
export const weekdayOf = (date) => (date.getDay() + 6) % 7;

/**
 * @param {import('./api.js').BusyStats|null|'loading'|'error'|undefined} stats  undefined: not requested yet
 * @param {number} day  weekday shown in the hour chart (0 = Monday)
 */
export function renderBusy(stationId, stats, day) {
  const id = escapeHtml(stationId);
  if (stats === undefined || stats === 'loading') return '<p class="popup-meta"><span class="spinner spinner-dark"></span> Loading busy times…</p>';
  if (stats === 'error') return '<p class="popup-meta">Couldn\'t load busy times</p>';
  if (stats === null) return '<p class="popup-meta">No busy times for this station yet</p>';

  const now = new Date();
  const today = weekdayOf(now);
  const share = (buckets) => {
    const samples = buckets.reduce((sum, b) => sum + b.samples, 0);
    return samples >= MIN_SAMPLES ? buckets.reduce((sum, b) => sum + b.inUse, 0) / samples : null;
  };
  const hours = Array.from({ length: 24 }, (_, hour) => share([stats.buckets[day * 24 + hour]]));
  const days = DAYS.map((_, d) => share(stats.buckets.slice(d * 24, d * 24 + 24)));
  const current = day === today ? now.getHours() : -1;

  const describeShare = (value) => (value === null ? 'no data' : `${Math.round(value * 100)}% in use`);
  const bar = (value, title, extra = '') => `
      <div class="busy-bar${extra}" title="${title}: ${describeShare(value)}">
        <span style="height:${value === null ? 0 : Math.max(4, Math.round(value * 100))}%"></span>
      </div>`;
  // One row per weekday: shows how busy the day is and selects it for the hour chart.
  const week = DAYS.map((name, d) => `
      <button type="button" class="busy-weekday${d === day ? ' busy-weekday-active' : ''}${d === today ? ' busy-weekday-today' : ''}"
              data-busy="${id}" data-busy-day="${d}" aria-pressed="${d === day}">
        ${bar(days[d], DAY_NAMES[d])}
        <span class="busy-weekday-label">${name}</span>
      </button>`).join('');

  return `
    <div class="busy">
      <div class="busy-week">${week}</div>
      <p class="busy-title">${day === today ? 'Today' : DAY_NAMES[day]} by hour</p>
      <div class="busy-chart busy-hours">${hours.map((v, h) => bar(v, `${h}:00`, h === current ? ' busy-now' : '')).join('')}</div>
      <div class="busy-axis"><span>0</span><span>6</span><span>12</span><span>18</span><span>24</span></div>
      <p class="popup-meta">${escapeHtml(describe(stats, hours[current]))}</p>
    </div>`;
}

function describe(stats, now) {
  const weeks = Math.max(1, Math.round((Date.now() - stats.since) / (7 * 86_400_000)));
  const basis = `share of sockets in use, last ${weeks === 1 ? 'week' : `${weeks} weeks`}`;
  return now === null || now === undefined ? basis : `Now usually ${Math.round(now * 100)}% in use · ${basis}`;
}
