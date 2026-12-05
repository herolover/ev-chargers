// Wires data, map, filters, account, places and location together.
import { DataNotReadyError, fetchStations } from './api.js';
import { createMap } from './map.js';
import { renderPopup } from './popup.js';
import { getPosition, watchPosition } from './geo.js';
import { LOGIN_URL, fetchAccount, signOut } from './account.js';
import { addPlace, deletePlace, fetchPlaces, movePlace } from './places.js';
import { ME, createPlacesBar, placePopup } from './placesBar.js';

const REFRESH_MS = 60_000;
const NOT_READY_RETRY_MS = 10_000;

const state = {
  stations: [],
  generatedAt: null,
  filters: { freeOnly: false, fastOnly: false },
  account: null, // {authEnabled, user}; null until loaded
  places: [],
  originId: ME, // where distances are measured from: ME (live location) or a place id
  cancelPick: null, // set while waiting for a tap on the map to add a place
};

const statusEl = document.getElementById('status');
const map = createMap(document.getElementById('map'), (station) => renderPopup(station, currentOrigin()));
const renderPlacesBar = createPlacesBar(document.getElementById('places'), {
  onSelect: selectOrigin,
  onAdd: togglePickMode,
  onSignIn: () => location.assign(LOGIN_URL),
  onAccount: confirmSignOut,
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

// ---- Account --------------------------------------------------------------

// Loads who is signed in and their places (on start and whenever the app returns to the foreground,
// so edits made on other devices show up).
async function loadAccount() {
  try {
    state.account = await fetchAccount();
    state.places = state.account.user ? await fetchPlaces() : [];
  } catch (err) {
    showStatus(`Couldn't load your places: ${err.message}`, true);
  }
  if (!state.places.some((p) => p.id === state.originId)) state.originId = ME;
  renderPlaces();
}

async function confirmSignOut() {
  if (!confirm(`Signed in as ${state.account.user.email}. Sign out?`)) return;
  await signOut();
  state.originId = ME;
  await loadAccount();
}

// ---- Places (each change is saved on the server straight away) -----------

function renderPlaces() {
  renderPlacesBar({
    places: state.places,
    activeId: state.originId,
    picking: Boolean(state.cancelPick),
    account: state.account,
  });
  map.showPlaces(state.places, (place) => placePopup(place, removePlace), onPlaceDragged);
}

// "+" starts pick mode: the next tap on the map becomes the place. Tapping it again cancels.
function togglePickMode() {
  if (state.cancelPick) return stopPicking();
  state.cancelPick = map.pickPoint(async (point) => {
    stopPicking();
    const name = prompt('Name for this place (e.g. Home, Work):')?.trim();
    if (!name) return;
    const place = await saving(() => addPlace(name, point));
    if (!place) return;
    state.places = [...state.places, place];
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

async function onPlaceDragged(place, point) {
  const moved = await saving(() => movePlace(place.id, point));
  if (moved) state.places = state.places.map((p) => (p.id === moved.id ? moved : p));
  renderPlaces(); // on failure this puts the marker back where it was
}

async function removePlace(place) {
  if (!confirm(`Remove "${place.name}"?`)) return;
  if ((await saving(() => deletePlace(place.id))) === undefined) return;
  state.places = state.places.filter((p) => p.id !== place.id);
  if (state.originId === place.id) state.originId = ME;
  renderPlaces();
}

// Runs a server call; on failure shows the error and returns undefined.
async function saving(call) {
  try {
    return await call();
  } catch (err) {
    showStatus(`Couldn't save: ${err.message}`, true);
    return undefined;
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

setupFilters();
renderPlaces();
loadAccount();
startLocation(false); // quiet on load: no location is fine
refresh();
setInterval(() => !document.hidden && refresh(), REFRESH_MS);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  refresh();
  loadAccount();
});
