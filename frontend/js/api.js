// The only place that knows the /api/stations protocol (defined in backend/stations/model.py).
// Everything else in the app works with the Station objects returned here.

const STATIONS_URL = '/api/stations';
const PROTOCOL_VERSION = 1;

/**
 * @typedef {Object} Station
 * @property {string} id
 * @property {number} lat
 * @property {number} lon
 * @property {string} operator
 * @property {number} freeSockets
 * @property {number} totalSockets
 * @property {boolean} fast
 * @property {Date|null} statusUpdatedAt  last status change, if the source reports it
 */

/** The server is up but hasn't finished its first data download yet (e.g. right after a restart). */
export class DataNotReadyError extends Error {
  constructor() {
    super('Charger data is still loading');
  }
}

/** @returns {Promise<{stations: Station[], generatedAt: Date}>} */
export async function fetchStations() {
  // 'no-cache' revalidates with the server's ETag: unchanged data costs a tiny 304, not a re-download.
  const res = await fetch(STATIONS_URL, { cache: 'no-cache' });
  if (res.status === 503) throw new DataNotReadyError();
  if (res.status === 429) throw new Error('too many downloads from your network, retrying in a minute');
  if (!res.ok) throw new Error(`Data request failed (${res.status})`);
  const document = await res.json();
  if (document.version !== PROTOCOL_VERSION) {
    throw new Error(`Unsupported data version ${document.version}, reload the page`);
  }
  return {
    stations: document.stations.map(toStation),
    generatedAt: new Date(document.generatedAt),
  };
}

function toStation(s) {
  return {
    id: s.id,
    lat: s.lat,
    lon: s.lon,
    operator: s.operator,
    freeSockets: s.freeSockets,
    totalSockets: s.totalSockets,
    fast: s.fast,
    statusUpdatedAt: s.statusUpdatedAt ? new Date(s.statusUpdatedAt) : null,
  };
}
