// Saved places (e.g. Home, Work): storage only.
// Always cached in this browser; also synced through the server once this device has
// the sync code, which it gets by opening a link ending in #sync=CODE (once per device).

const PLACES_KEY = 'places.v1';
const SYNC_CODE_KEY = 'syncCode.v1';
const PLACES_URL = '/api/places';

/**
 * @typedef {Object} Place
 * @property {string} id
 * @property {string} name
 * @property {number} lat
 * @property {number} lon
 */

/** @returns {Place} a new place, or an updated copy when an existing id is passed */
export function createPlace(name, { lat, lon }, id = Date.now().toString(36)) {
  return { id, name, lat: round(lat), lon: round(lon) };
}

/** Moves a sync code from the URL (#sync=CODE) into storage and removes it from the address bar. */
export function adoptSyncCodeFromUrl() {
  const match = location.hash.match(/^#sync=([\w-]+)$/);
  if (!match) return;
  writeLocal(SYNC_CODE_KEY, match[1]);
  history.replaceState(null, '', location.pathname + location.search); // keep it out of screenshots
}

export const isSyncEnabled = () => Boolean(readLocal(SYNC_CODE_KEY));

/** @returns {Place[]} the copy cached in this browser */
export function loadCachedPlaces() {
  const places = readLocal(PLACES_KEY);
  return Array.isArray(places) ? places : [];
}

/**
 * Brings this device in line with the server. If the server has nothing yet but this
 * device has places (e.g. saved before sync was set up), they are uploaded instead.
 * @returns {Promise<Place[]>}
 */
export async function syncPlaces() {
  const cached = loadCachedPlaces();
  const remote = await request('GET');
  if (remote.length === 0 && cached.length > 0) return savePlaces(cached);
  writeLocal(PLACES_KEY, remote);
  return remote;
}

/** Saves locally and, with sync enabled, on the server. Throws if the server rejects it. */
export async function savePlaces(places) {
  writeLocal(PLACES_KEY, places);
  return isSyncEnabled() ? request('PUT', places) : places;
}

async function request(method, places) {
  const res = await fetch(PLACES_URL, {
    method,
    headers: { Authorization: `Bearer ${readLocal(SYNC_CODE_KEY)}`, 'Content-Type': 'application/json' },
    body: places && JSON.stringify(places),
    cache: 'no-store',
  });
  if (res.status === 401) throw new Error('sync code is wrong, open the sync link again');
  if (!res.ok) throw new Error(`server answered ${res.status}`);
  return res.json();
}

function readLocal(key) {
  try {
    return JSON.parse(localStorage.getItem(key));
  } catch {
    return null; // storage blocked or corrupt
  }
}

function writeLocal(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // storage blocked (e.g. private mode): places then last only for this visit
  }
}

const round = (degrees) => Math.round(degrees * 1e6) / 1e6; // ~10 cm
