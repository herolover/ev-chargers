// Wires data, map, filters and location together.
import { DataNotReadyError, fetchStations } from './api.js';
import { createMap } from './map.js';
import { renderPopup } from './popup.js';
import { getPosition, watchPosition } from './geo.js';

const REFRESH_MS = 60_000;
const NOT_READY_RETRY_MS = 10_000;

const state = {
  stations: [],
  generatedAt: null,
  filters: { freeOnly: false, fastOnly: false },
};

const statusEl = document.getElementById('status');
const map = createMap(document.getElementById('map'), (station) => renderPopup(station, getPosition()));

function visibleStations() {
  const { freeOnly, fastOnly } = state.filters;
  return state.stations.filter((s) => (!freeOnly || s.freeSockets > 0) && (!fastOnly || s.fast));
}

function render() {
  map.render(visibleStations());
  const time = state.generatedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  showStatus(`${state.stations.length.toLocaleString()} stations · updated ${time}`);
}

function showStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle('error', isError);
}

async function refresh() {
  try {
    Object.assign(state, await fetchStations());
    render();
  } catch (err) {
    if (err instanceof DataNotReadyError) {
      showStatus('Loading charger data…');
      setTimeout(refresh, NOT_READY_RETRY_MS);
    } else {
      showStatus(`Couldn't load chargers: ${err.message}`, true);
    }
  }
}

function setupFilters() {
  for (const button of document.querySelectorAll('[data-filter]')) {
    button.addEventListener('click', () => {
      const key = button.dataset.filter;
      state.filters[key] = !state.filters[key];
      button.setAttribute('aria-pressed', state.filters[key]);
      render();
    });
  }
}

// Location is optional: without it the map works, just without distances.
function setupLocation() {
  let centerOnNextFix = true;
  const start = (reportErrors) =>
    watchPosition(
      (position) => {
        map.showUser(position);
        if (centerOnNextFix) map.centerOn(position);
        centerOnNextFix = false;
      },
      (message) => reportErrors && showStatus(message, true),
    );

  document.getElementById('locate').addEventListener('click', () => {
    const position = getPosition();
    if (position) return map.centerOn(position);
    centerOnNextFix = true;
    start(true); // retry from a tap: Safari may only prompt after a user gesture
  });
  start(false); // quiet on load: no location is fine
}

setupFilters();
setupLocation();
refresh();
setInterval(() => !document.hidden && refresh(), REFRESH_MS);
document.addEventListener('visibilitychange', () => !document.hidden && refresh());
