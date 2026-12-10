// The only place that knows the /api/stations protocol (defined in backend/stations/viewport.py).
// Everything else in the app works with the objects returned here.

const STATIONS_URL = '/api/stations';
const PROTOCOL_VERSION = 2;

/**
 * @typedef {Object} Station
 * @property {string} id
 * @property {number} lat
 * @property {number} lon
 * @property {string} operator
 * @property {number|null} freeSockets   null: no live status in the data (see statusOnRequest)
 * @property {number} totalSockets
 * @property {boolean} fast
 * @property {Date|null} statusUpdatedAt  last status change, if the source reports it
 * @property {boolean} statusOnRequest    live status can be looked up with fetchLiveStatus()
 * @property {LiveStatus|null} live       the last lookup, if one finished in the last 15 minutes
 * @property {Point[]|null} points        per charging point, when the feed reports them
 * @property {Price[]} prices             ad-hoc prices right now incl. VAT, cheapest first (empty: not published)
 *
 * @typedef {Object} Price
 * @property {number|null} perKwh
 * @property {number|null} perSession     start fee
 * @property {number|null} perHour        time-based charge from the start
 * @property {string} currency
 *
 * @typedef {Object} Point
 * @property {'free'|'occupied'|'unavailable'|'unknown'} status   unavailable: out of order; unknown: no status sent
 * @property {Date|null} since            its last update (in practice: its last status change)
 *
 * @typedef {Object} LiveStatus  a lookup's progress; checks stop at the first free charging point
 * @property {'queued'|'checking'|'done'|'failed'|'busy'} state   busy: server has too many lookups waiting
 * @property {number} ahead      queued: lookups before this one
 * @property {number} checked    charging points checked so far
 * @property {number} total      charging points at the station
 * @property {number} free       free among those checked
 * @property {Point[]} points    the checked charging points
 * @property {Date|null} checkedAt  when a finished lookup finished
 *
 * @typedef {Object} Cluster  many stations summed up, when an area holds too many to send
 * @property {number} lat
 * @property {number} lon
 * @property {number} stations
 * @property {number} freeSockets
 * @property {number} totalSockets
 *
 * @typedef {Object} Area
 * @property {number} west
 * @property {number} south
 * @property {number} east
 * @property {number} north
 * @property {number} zoom
 */

/** The server is up but hasn't finished its first data download yet (e.g. right after a restart). */
export class DataNotReadyError extends Error {
  constructor() {
    super('Charger data is still loading');
  }
}

/**
 * Chargers in an area: individual stations, or clusters when there are too many.
 * @param {Area} area
 * @param {{freeOnly: boolean, fastOnly: boolean}} filters
 * @param {AbortSignal} signal
 * @returns {Promise<{generatedAt: Date, stations: Station[]|null, clusters: Cluster[]|null}>}
 */
export async function fetchArea(area, filters, signal) {
  const round = (value) => value.toFixed(4); // ~10 m: keeps URLs short and repeatable
  const params = new URLSearchParams({
    bbox: [area.west, area.south, area.east, area.north].map(round).join(','),
    zoom: area.zoom,
  });
  if (filters.freeOnly) params.set('free', '1');
  if (filters.fastOnly) params.set('fast', '1');

  // 'no-cache' revalidates with the server's ETag: unchanged data costs a tiny 304, not a re-download.
  const res = await fetch(`${STATIONS_URL}?${params}`, { cache: 'no-cache', signal });
  if (res.status === 503) throw new DataNotReadyError();
  if (res.status === 429) throw new Error('too many requests from your network, retrying in a minute');
  if (!res.ok) throw new Error(`Data request failed (${res.status})`);
  const document = await res.json();
  if (document.version !== PROTOCOL_VERSION) {
    throw new Error(`Unsupported data version ${document.version}, reload the page`);
  }
  return {
    generatedAt: new Date(document.generatedAt),
    stations: document.stations ? document.stations.map(toStation) : null,
    clusters: document.clusters ? document.clusters.map(toCluster) : null,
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
    statusOnRequest: Boolean(s.statusOnRequest),
    live: s.live ? toLiveStatus(s.live) : null,
    points: s.points ? s.points.map(toPoint) : null,
    prices: s.prices ?? [],
  };
}

const toPoint = (p) => ({ status: p.status, since: p.since ? new Date(p.since) : null });
const toDate = (text) => (text ? new Date(text) : null);

/** Starts (or follows) a live status lookup; call again to see progress. @returns {Promise<LiveStatus>} */
export async function fetchLiveStatus(stationId) {
  const res = await fetch(`${STATIONS_URL}/${encodeURIComponent(stationId)}/status`, { cache: 'no-store' });
  return toLiveStatus(res.ok ? await res.json() : { state: 'failed' });
}

/**
 * @typedef {Object} BusyStats  how busy a station usually is; buckets[weekday * 24 + hour], weekday 0 = Monday
 * @property {number} samples           weighted samples in total (recent weeks count more)
 * @property {Date} since               when the server started collecting
 * @property {{samples: number, inUse: number, full: number}[]} buckets   sums: divide by samples for averages
 */

/** @returns {Promise<BusyStats|null>} null: no data for this station yet */
export async function fetchBusyStats(stationId) {
  const res = await fetch(`${STATIONS_URL}/${encodeURIComponent(stationId)}/busy`, { cache: 'no-store' });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Busy times request failed (${res.status})`);
  const s = await res.json();
  return {
    samples: s.samples,
    since: new Date(s.since),
    buckets: s.buckets.map(([samples, inUse, full]) => ({ samples, inUse, full })),
  };
}

function toLiveStatus(s) {
  return {
    state: s.state,
    ahead: s.ahead ?? 0,
    checked: s.checked ?? 0,
    total: s.total ?? 0,
    free: s.free ?? 0,
    points: (s.points ?? []).map(toPoint),
    checkedAt: toDate(s.checkedAt),
  };
}

function toCluster(c) {
  return { lat: c.lat, lon: c.lon, stations: c.stations, freeSockets: c.freeSockets, totalSockets: c.totalSockets };
}
