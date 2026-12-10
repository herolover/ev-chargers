// Wires data, map, filters, account, places and location together.
import { DataNotReadyError, fetchArea, fetchBusyStats, fetchLiveStatus } from './api.js';
import { weekdayOf } from './busyChart.js';
import { createMap } from './map.js';
import { renderPopup } from './popup.js';
import { getPosition, watchPosition } from './geo.js';
import { LOGIN_URL, fetchAccount, signOut } from './account.js';
import { addPlace, deletePlace, fetchPlaces, movePlace } from './places.js';
import { ME, createPlacesBar, placePopup } from './placesBar.js';

const REFRESH_MS = 60_000;
const NOT_READY_RETRY_MS = 10_000;
const LIVE_STATUS_POLL_MS = 3_000;

const state = {
  generatedAt: null, // when the server last refreshed the data on screen
  filters: { freeOnly: false, fastOnly: false },
  account: null, // {authEnabled, user}; null until loaded
  places: [],
  originId: ME, // where distances are measured from: ME (live location) or a place id
  cancelPick: null, // set while waiting for a tap on the map to add a place
};

const statusEl = document.getElementById('status');
const liveStatus = new Map(); // station id -> LiveStatus of the lookup followed while its popup is open
const busyTimes = new Map(); // station id -> BusyStats | null | 'loading' | 'error', fetched when its popup opens
let busyDay = weekdayOf(new Date()); // weekday shown in the busy-times hour chart
const map = createMap(document.getElementById('map'), {
  popupContent: (station) => renderPopup(station, currentOrigin(), liveStatus.get(station.id) ?? station.live,
    { stats: busyTimes.get(station.id), day: busyDay }),
  onAreaChange: loadArea,
  onStationOpen: (station) => {
    followLiveStatus(station);
    if (station && !station.statusOnRequest) loadBusyTimes(station.id);
  },
});
const renderPlacesBar = createPlacesBar(document.getElementById('places'), {
  onSelect: selectOrigin,
  onAdd: togglePickMode,
  onSignIn: () => location.assign(LOGIN_URL),
  onAccount: confirmSignOut,
});

// ---- Stations -------------------------------------------------------------

let pending = null; // AbortController of the request in flight

// Loads the chargers for what's on screen (plus a margin); a newer request cancels an older one.
async function loadArea() {
  pending?.abort();
  const request = (pending = new AbortController());
  const area = map.area();
  try {
    const data = await fetchArea(area, state.filters, request.signal);
    state.generatedAt = data.generatedAt;
    map.render(area, data);
    showUpdated();
  } catch (err) {
    if (err.name === 'AbortError') return;
    if (err instanceof DataNotReadyError) {
      showStatus('Loading charger data…');
      setTimeout(loadArea, NOT_READY_RETRY_MS);
    } else {
      showStatus(`Couldn't load chargers: ${err.message}`, true);
    }
  }
}

function showUpdated() {
  const time = state.generatedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  showStatus(`Updated ${time}`);
}

function showStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle('error', isError);
}

// ---- Live status on request (stations whose feed has no bulk status) -------

let following = 0; // bumped whenever a popup opens or closes: stops the previous polling loop

// Asks the server for the station's live status and keeps polling until the lookup ends or the popup closes.
// The server re-checks only results older than 3 minutes; newer ones come straight back.
async function followLiveStatus(station) {
  const ticket = ++following;
  if (!station?.statusOnRequest) return;
  liveStatus.delete(station.id); // show the last result (station.live) until this lookup answers
  while (ticket === following) {
    let status;
    try {
      status = await fetchLiveStatus(station.id);
    } catch {
      status = { state: 'failed', ahead: 0, checked: 0, total: 0, free: 0, points: [], checkedAt: null };
    }
    if (ticket !== following) return;
    liveStatus.set(station.id, status);
    map.updateOpenPopup();
    if (status.state === 'done') return loadArea(); // recolours the pin (the server now includes the result)
    if (status.state !== 'queued' && status.state !== 'checking') return;
    await new Promise((resolve) => setTimeout(resolve, LIVE_STATUS_POLL_MS));
  }
}

// ---- Busy times (fetched when a station's popup opens, ~2 KB; never with the map data) -------

// Capture phase, and the click stops here: the popup is redrawn straight away, and Leaflet would take a click on
// an element that's no longer in the page for a click on the map, and close the popup.
document.addEventListener('click', (event) => {
  const target = event.target.closest('[data-busy]');
  if (!target) return;
  event.preventDefault();
  event.stopPropagation();
  busyDay = Number(target.dataset.busyDay);
  map.updateOpenPopup();
}, true);

async function loadBusyTimes(stationId) {
  busyDay = weekdayOf(new Date());
  const known = busyTimes.get(stationId);
  if (known && known !== 'error') return map.updateOpenPopup(); // loading, or loaded this visit: changes slowly
  busyTimes.set(stationId, 'loading');
  map.updateOpenPopup();
  try {
    busyTimes.set(stationId, await fetchBusyStats(stationId));
  } catch {
    busyTimes.set(stationId, 'error');
  }
  map.updateOpenPopup();
}

function setupFilters() {
  for (const button of document.querySelectorAll('[data-filter]')) {
    button.addEventListener('click', () => {
      const key = button.dataset.filter;
      state.filters[key] = !state.filters[key];
      button.setAttribute('aria-pressed', state.filters[key]);
      loadArea();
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
  if (state.generatedAt) showUpdated(); // restore the normal status line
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
loadArea();
setInterval(() => !document.hidden && loadArea(), REFRESH_MS);
document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  loadArea();
  loadAccount();
});
