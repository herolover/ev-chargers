// The signed-in user's saved places (e.g. Home, Work), stored on the server.

const PLACES_URL = '/api/places';

/**
 * @typedef {Object} Place
 * @property {number} id
 * @property {string} name
 * @property {number} lat
 * @property {number} lon
 */

/** @returns {Promise<Place[]>} */
export const fetchPlaces = () => request('GET', PLACES_URL);

/** @returns {Promise<Place>} */
export const addPlace = (name, { lat, lon }) => request('POST', PLACES_URL, { name, lat, lon });

/** @returns {Promise<Place>} */
export const movePlace = (id, { lat, lon }) => request('PATCH', `${PLACES_URL}/${id}`, { lat, lon });

export const deletePlace = (id) => request('DELETE', `${PLACES_URL}/${id}`);

async function request(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body && JSON.stringify(body),
    cache: 'no-store',
  });
  if (res.status === 401) throw new Error('you are signed out, please sign in again');
  if (!res.ok) {
    const { error } = await res.json().catch(() => ({}));
    throw new Error(error || `server answered ${res.status}`);
  }
  return res.status === 204 ? null : res.json();
}
