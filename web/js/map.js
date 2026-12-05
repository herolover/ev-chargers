// Leaflet map: station markers in clusters, saved places, and the user's location dot.
/* global L */
import { escapeHtml } from './html.js';

const COVERED_AREA = [[49.4, 3.3], [53.6, 7.3]]; // Netherlands + Luxembourg
const USER_ZOOM = 15;
// Keep popups clear of the floating toolbar (top) and places bar + zoom buttons (bottom).
const POPUP_OPTIONS = { autoPanPaddingTopLeft: [16, 110], autoPanPaddingBottomRight: [70, 80] };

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
  const placesLayer = L.layerGroup().addTo(map);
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

  // placePopup(place) returns the popup content; onMove(place, {lat, lon}) is called after a drag.
  function showPlaces(places, placePopup, onMove) {
    placesLayer.clearLayers();
    for (const place of places) {
      const icon = divIcon(`<div class="place-pin">${escapeHtml(place.name)}</div>`);
      L.marker([place.lat, place.lon], { icon, zIndexOffset: 900, draggable: true })
        .bindPopup(() => placePopup(place), POPUP_OPTIONS)
        .on('dragend', (event) => {
          const { lat, lng } = event.target.getLatLng();
          onMove(place, { lat, lon: lng });
        })
        .addTo(placesLayer);
    }
  }

  // Calls onPick({lat, lon}) on the next tap on the map; returns a function that cancels it.
  function pickPoint(onPick) {
    const handler = ({ latlng }) => {
      cancel();
      onPick({ lat: latlng.lat, lon: latlng.lng });
    };
    const cancel = () => {
      map.off('click', handler);
      element.classList.remove('picking');
    };
    map.on('click', handler);
    element.classList.add('picking');
    return cancel;
  }

  function centerOn({ lat, lon }) {
    map.setView([lat, lon], Math.max(map.getZoom(), USER_ZOOM));
  }

  return { render, showUser, showPlaces, pickPoint, centerOn };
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
