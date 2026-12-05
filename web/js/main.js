// Wires data, map, filters, places and location together.
import { DataNotReadyError, fetchStations } from './api.js';
import { createMap } from './map.js';
import { renderPopup } from './popup.js';
import { getPosition, watchPosition } from './geo.js';
import { adoptSyncCodeFromUrl, createPlace, isSyncEnabled, loadCachedPlaces, savePlaces, syncPlaces } from './places.js';
import { ME, createPlacesBar, placePopup } from './placesBar.js';

const REFRESH_MS = 60_000;
const NOT_READY_RETRY_MS = 10_000;

const state = {
  stations: [],
  generatedAt: null,
  filters: { freeOnly: false, fastOnly: false },
  places: [],
  originId: ME, // where distances are measured from: ME (live location) or a place id
  cancelPick: null, // set while waiting for a tap on the map to add a place
};

const statusEl = document.getElementById('status');
const map = createMap(document.getElementById('map'), (station) => renderPopup(station, currentOrigin()));
const renderPlacesBar = createPlacesBar(document.getElementById('places'), {
  onSelect: selectOrigin,
  onAdd: togglePickMode,
});

// ---- Stations -------------------------------------------------------------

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

// ---- Origin: live location or a saved place -------------------------------

function currentOrigin() {
  if (state.originId === ME) {
    const position = getPosition();
    return position && { ...position, name: null };
  }
  const place = state.places.find((p) => p.id === state.originId);
  return place && { lat: place.lat, lon: place.lon, name: place.name };
}

function selectOrigin(id) {
  state.originId = id;
  renderPlaces();
  if (id === ME) return locateMe();
  map.centerOn(currentOrigin());
}

// ---- Places ---------------------------------------------------------------

function renderPlaces() {
  renderPlacesBar(state.places, state.originId, Boolean(state.cancelPick));
  map.showPlaces(state.places, (place) => placePopup(place, removePlace), movePlace);
}

// "+" starts pick mode: the next tap on the map becomes the place. Tapping it again cancels.
function togglePickMode() {
  if (state.cancelPick) return stopPicking();
  state.cancelPick = map.pickPoint((point) => {
    stopPicking();
    const name = prompt('Name for this place (e.g. Home, Work):')?.trim();
    if (!name) return;
    const place = createPlace(name, point);
    updatePlaces([...state.places, place]);
    selectOrigin(place.id);
  });
  showStatus('Tap the map where the place is');
  renderPlaces();
}

function stopPicking() {
  state.cancelPick?.();
  state.cancelPick = null;
  renderPlaces();
  if (state.generatedAt) render(); // restore the normal status line
}

function movePlace(place, point) {
  updatePlaces(state.places.map((p) => (p.id === place.id ? createPlace(p.name, point, p.id) : p)));
}

function removePlace(place) {
  if (!confirm(`Remove "${place.name}"?`)) return;
  if (state.originId === place.id) state.originId = ME;
  updatePlaces(state.places.filter((p) => p.id !== place.id));
}

function updatePlaces(places) {
  state.places = places;
  renderPlaces();
  savePlaces(places).catch((err) => showStatus(`Places saved on this device only: ${err.message}`, true));
}

// Pulls places changed on other devices (on start and whenever the app comes back to the foreground).
async function pullPlaces() {
  if (!isSyncEnabled()) return;
  try {
    state.places = await syncPlaces();
    if (!state.places.some((p) => p.id === state.originId)) state.originId = ME;
    renderPlaces();
  } catch (err) {
    showStatus(`Couldn't sync places: ${err.message}`, true);
  }
}

// ---- Live location (optional: without it the map works, just without "Me") --

let centerOnNextFix = true;

function startLocation(reportErrors) {
  watchPosition(
    (position) => {
      map.showUser(position);
      if (centerOnNextFix && state.originId === ME) map.centerOn(position);
      centerOnNextFix = false;
    },
    (message) => reportErrors && showStatus(message, true),
  );
}

function locateMe() {
  const position = getPosition();
  if (position) return map.centerOn(position);
  centerOnNextFix = true;
  startLocation(true); // retry from a tap: Safari may only prompt after a user gesture
}

// ---- Start ----------------------------------------------------------------

adoptSyncCodeFromUrl();
state.places = loadCachedPlaces();
setupFilters();
renderPlaces();
pullPlaces();
startLocation(false); // quiet on load: no location is fine
refresh();
setInterval(() => !document.hidden && refresh(), REFRESH_MS);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  refresh();
  pullPlaces();
});
