// Saved places (e.g. Home, Work), kept only in this browser: they never reach the server.

const STORAGE_KEY = 'places.v1';

/**
 * @typedef {Object} Place
 * @property {string} id
 * @property {string} name
 * @property {number} lat
 * @property {number} lon
 */

/** @returns {Place[]} */
export function loadPlaces() {
  try {
    const places = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return Array.isArray(places) ? places : [];
  } catch {
    return []; // storage blocked or corrupt: start with no places
  }
}

/** @returns {boolean} whether the places were saved */
export function savePlaces(places) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(places));
    return true;
  } catch {
    return false;
  }
}

/** @returns {Place} */
export function createPlace(name, { lat, lon }) {
  return { id: Date.now().toString(36), name, lat, lon };
}
