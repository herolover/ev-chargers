// Leaflet map: station markers in clusters, plus the user's location dot.
/* global L */

const COVERED_AREA = [[49.4, 3.3], [53.6, 7.3]]; // Netherlands + Luxembourg
const USER_ZOOM = 15;
// Keep popups clear of the floating toolbar (top) and buttons (bottom right).
const POPUP_OPTIONS = { autoPanPaddingTopLeft: [16, 110], autoPanPaddingBottomRight: [70, 16] };

export function createMap(element, popupContent) {
  const map = L.map(element, { zoomControl: false }).fitBounds(COVERED_AREA);
  L.control.zoom({ position: 'bottomright' }).addTo(map);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · Data: <a href="https://opendata.ndw.nu/">NDW</a>, <a href="https://data.public.lu/">data.public.lu</a>',
  }).addTo(map);

  const clusters = L.markerClusterGroup({
    chunkedLoading: true,
    showCoverageOnHover: false,
    maxClusterRadius: 50,
    disableClusteringAtZoom: 15, // street level: show every station
    iconCreateFunction: clusterIcon,
  }).addTo(map);

  const markers = new Map(); // station id -> marker
  let userMarker = null;

  // Syncs markers with the given stations, keeping existing markers (and open popups).
  function render(stations) {
    const wanted = new Set(stations.map((s) => s.id));
    const stale = [];
    for (const [id, marker] of markers) {
      if (!wanted.has(id)) {
        stale.push(marker);
        markers.delete(id);
      }
    }
    clusters.removeLayers(stale);

    const added = [];
    for (const station of stations) {
      const marker = markers.get(station.id);
      if (marker) updateMarker(marker, station);
      else added.push(createMarker(station));
    }
    clusters.addLayers(added);
    clusters.refreshClusters();
  }

  function createMarker(station) {
    const marker = L.marker([station.lat, station.lon], { icon: stationIcon(station) });
    marker.station = station;
    marker.bindPopup((layer) => popupContent(layer.station), POPUP_OPTIONS);
    markers.set(station.id, marker);
    return marker;
  }

  function updateMarker(marker, station) {
    const previous = marker.station;
    const changed = previous.freeSockets !== station.freeSockets || previous.totalSockets !== station.totalSockets;
    marker.station = station;
    if (changed) marker.setIcon(stationIcon(station));
    if (marker.isPopupOpen()) marker.getPopup().update();
  }

  function showUser({ lat, lon }) {
    if (userMarker) userMarker.setLatLng([lat, lon]);
    else userMarker = L.marker([lat, lon], { icon: divIcon('<div class="user-dot"></div>'), interactive: false, zIndexOffset: 1000 }).addTo(map);
  }

  function centerOn({ lat, lon }) {
    map.setView([lat, lon], Math.max(map.getZoom(), USER_ZOOM));
  }

  return { render, showUser, centerOn };
}

function stationIcon(station) {
  const state = station.freeSockets > 0 ? 'free' : 'busy';
  const fast = station.fast ? ' pin-fast' : '';
  return divIcon(`<div class="pin pin-${state}${fast}">${station.freeSockets}/${station.totalSockets}</div>`);
}

// Cluster label = free sockets inside it; colour = how scarce they are.
function clusterIcon(cluster) {
  let free = 0;
  let total = 0;
  for (const marker of cluster.getAllChildMarkers()) {
    free += marker.station.freeSockets;
    total += marker.station.totalSockets;
  }
  const state = free === 0 ? 'busy' : free / total < 0.25 ? 'few' : 'free';
  return divIcon(`<div class="cluster cluster-${state}" title="${free} of ${total} sockets free">${free}</div>`);
}

const divIcon = (html) => L.divIcon({ html, className: '', iconSize: null });
