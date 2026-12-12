// Leaflet map: chargers (stations, or server clusters when zoomed out), saved places, the user's location dot.
/* global L */
import { escapeHtml } from './html.js';

const COVERED_AREA = [[49.4, 2.5], [53.6, 7.3]]; // Netherlands, Belgium, Luxembourg
const USER_ZOOM = 15;
const AREA_MARGIN = 0.5; // load half a screen extra on every side, so small pans need no request
const CLUSTER_ZOOM_STEP = 2;
const HOLD_MS = 500; // saved places move only after a long press, so scrolling over one can't move it
const HOLD_TOLERANCE_PX = 8; // more movement while holding = panning the map, not holding
// Keep popups clear of the floating toolbar (top) and places bar + zoom buttons (bottom).
const POPUP_OPTIONS = { autoPanPaddingTopLeft: [16, 110], autoPanPaddingBottomRight: [70, 80] };

/**
 * @param {HTMLElement} element
 * @param {Object} handlers
 * @param {(station) => string} handlers.popupContent  html for a station's popup
 * @param {() => void} handlers.onAreaChange           the map moved outside the loaded data
 * @param {(station|null) => void} handlers.onStationOpen  a station's popup opened (null: closed)
 */
export function createMap(element, { popupContent, onAreaChange, onStationOpen }) {
  const map = L.map(element, { zoomControl: false }).fitBounds(COVERED_AREA);
  L.control.zoom({ position: 'bottomright' }).addTo(map);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · Data: <a href="https://opendata.ndw.nu/">NDW</a>, <a href="https://data.public.lu/">data.public.lu</a>, <a href="https://www.eco-movement.com/">Eco-Movement</a>',
  }).addTo(map);

  const clusters = L.markerClusterGroup({
    chunkedLoading: true,
    showCoverageOnHover: false,
    maxClusterRadius: 50,
    disableClusteringAtZoom: 15, // street level: show every station
    iconCreateFunction: markerClusterIcon,
  }).addTo(map);

  const markers = new Map(); // station id -> marker
  const summaries = L.layerGroup().addTo(map); // server clusters
  let loaded = null; // {bounds, zoom, clustered} of the data on screen
  let openMarker = null; // station marker whose popup is open
  const placesLayer = L.layerGroup().addTo(map);
  let userMarker = null;

  map.on('moveend', () => needsData() && onAreaChange());

  function needsData() {
    if (!loaded) return true;
    if (!loaded.bounds.contains(map.getBounds())) return true;
    return loaded.clustered && loaded.zoom !== map.getZoom(); // clusters only fit the zoom they were made for
  }

  /** The area to load for the current view: what's visible plus a margin. */
  function area() {
    const bounds = map.getBounds().pad(AREA_MARGIN);
    return { west: bounds.getWest(), south: bounds.getSouth(), east: bounds.getEast(), north: bounds.getNorth(), zoom: Math.round(map.getZoom()) };
  }

  /** Shows what the server returned for an area (see api.js fetchArea). */
  function render(requested, { stations, clusters }) {
    loaded = {
      bounds: L.latLngBounds([requested.south, requested.west], [requested.north, requested.east]),
      zoom: requested.zoom,
      clustered: Boolean(clusters),
    };
    renderStations(stations ?? []);
    summaries.clearLayers();
    for (const cluster of clusters ?? []) {
      L.marker([cluster.lat, cluster.lon], { icon: clusterIcon(cluster.freeSockets, cluster.totalSockets, cluster.stations) })
        .on('click', () => map.setView([cluster.lat, cluster.lon], map.getZoom() + CLUSTER_ZOOM_STEP))
        .addTo(summaries);
    }
  }

  // Syncs markers with the given stations, keeping existing markers (and open popups).
  function renderStations(stations) {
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
    const pin = stationPin(station);
    const marker = L.marker([station.lat, station.lon], { icon: divIcon(pin) });
    marker.station = station;
    marker.pin = pin;
    marker.bindPopup((layer) => popupContent(layer.station), POPUP_OPTIONS);
    marker.on('popupopen', () => {
      openMarker = marker;
      onStationOpen(marker.station);
    });
    marker.on('popupclose', () => {
      if (openMarker !== marker) return;
      openMarker = null;
      onStationOpen(null);
    });
    markers.set(station.id, marker);
    return marker;
  }

  function updateMarker(marker, station) {
    const pin = stationPin(station);
    marker.station = station;
    if (pin !== marker.pin) {
      marker.pin = pin;
      marker.setIcon(divIcon(pin));
    }
    if (marker.isPopupOpen()) marker.getPopup().update();
  }

  /** Re-renders the open station popup (e.g. when its live status arrives). */
  function updateOpenPopup() {
    openMarker?.getPopup().update();
  }

  function showUser({ lat, lon }) {
    if (userMarker) userMarker.setLatLng([lat, lon]);
    else userMarker = L.marker([lat, lon], { icon: divIcon('<div class="user-dot"></div>'), interactive: false, zIndexOffset: 1000 }).addTo(map);
  }

  // placePopup(place) returns the popup content; onMove(place, {lat, lon}) is called after a move.
  // A tap opens the popup and a drag pans the map; holding HOLD_MS makes the pin movable (see holdToMove).
  function showPlaces(places, placePopup, onMove) {
    placesLayer.clearLayers();
    for (const place of places) {
      const icon = divIcon(`<div class="place-pin">${escapeHtml(place.name)}</div>`);
      const marker = L.marker([place.lat, place.lon], { icon, zIndexOffset: 900 })
        .bindPopup(() => placePopup(place), POPUP_OPTIONS)
        .addTo(placesLayer);
      marker.getElement().addEventListener('pointerdown', (event) => moves.start(event, marker, (point) => onMove(place, point)));
    }
  }
  const moves = holdToMove(map);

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

  return { area, render, updateOpenPopup, showUser, showPlaces, pickPoint, centerOn };
}

// Long press on a saved place, then drag: the pin grows while held, then turns blue and follows the pointer;
// releasing calls onMove({lat, lon}). Moving before the hold completes, or a second finger, cancels the hold
// (the map pans or zooms as usual).
function holdToMove(map) {
  const toast = document.createElement('div');
  toast.className = 'move-toast';
  map.getContainer().parentElement.append(toast);
  let toastTimer = null;
  let hold = null; // {pointerId, x, y, timer, marker, pin, onMove, moving, moved, offset}
  let suppressClick = false;

  function showToast(text, hideAfterMs) {
    clearTimeout(toastTimer);
    toast.textContent = text;
    toast.classList.add('move-toast-shown');
    if (hideAfterMs) toastTimer = setTimeout(() => toast.classList.remove('move-toast-shown'), hideAfterMs);
  }

  function start(event, marker, onMove) {
    if (hold || (event.pointerType === 'mouse' && event.button !== 0)) return;
    const pin = marker.getElement().querySelector('.place-pin');
    hold = { pointerId: event.pointerId, x: event.clientX, y: event.clientY, marker, pin, onMove };
    pin.classList.add('place-pin-holding');
    hold.timer = setTimeout(startMoving, HOLD_MS);
  }

  function startMoving() {
    hold.moving = true;
    hold.pin.classList.replace('place-pin-holding', 'place-pin-moving');
    navigator.vibrate?.(15);
    map.closePopup();
    map.dragging.disable(); // the pointer now moves the pin, not the map
    // Keep the pin where it is relative to the pointer, so it doesn't jump.
    const pointer = map.mouseEventToContainerPoint({ clientX: hold.x, clientY: hold.y });
    hold.offset = map.latLngToContainerPoint(hold.marker.getLatLng()).subtract(pointer);
    showToast('Drag to move · release to save');
  }

  function end() {
    if (!hold) return;
    clearTimeout(hold.timer);
    hold.pin.classList.remove('place-pin-holding', 'place-pin-moving');
    if (hold.moving) map.dragging.enable();
    hold = null;
  }

  document.addEventListener('pointermove', (event) => {
    if (!hold || event.pointerId !== hold.pointerId) return;
    if (!hold.moving) {
      if (Math.hypot(event.clientX - hold.x, event.clientY - hold.y) > HOLD_TOLERANCE_PX) end(); // panning
      return;
    }
    event.preventDefault();
    hold.moved = true;
    hold.marker.setLatLng(map.containerPointToLatLng(map.mouseEventToContainerPoint(event).add(hold.offset)));
  }, { passive: false });

  document.addEventListener('pointerup', (event) => {
    if (!hold || event.pointerId !== hold.pointerId) return;
    if (hold.moving) {
      // The click that follows would open the place's popup.
      suppressClick = true;
      setTimeout(() => { suppressClick = false; }, 400);
      if (hold.moved) {
        const { lat, lng } = hold.marker.getLatLng();
        showToast('Saved', 1200);
        hold.onMove({ lat, lon: lng });
      } else {
        showToast('', 1); // held without moving: nothing changes
      }
    }
    end();
  });
  document.addEventListener('pointercancel', end);
  // A second finger (pinch zoom): not a hold.
  document.addEventListener('pointerdown', (event) => { if (hold && event.pointerId !== hold.pointerId) end(); });
  map.on('zoomstart', () => { if (hold && !hold.moving) end(); });
  // Capture phase: before Leaflet sees it.
  map.getContainer().addEventListener('click', (event) => {
    if (!suppressClick) return;
    event.stopPropagation();
    event.preventDefault();
  }, true);

  return { start };
}

// Pin html: "free/total", coloured by whether anything is free. Stations without live status in the data are
// grey ("?/total") until someone looks them up; a lookup stops at the first free point, hence "1+/4", and
// "0?/8" (amber) when the points checked were all busy but not every point was checked.
function stationPin(station) {
  const fast = station.fast ? ' pin-fast' : '';
  const { live } = station;
  let state;
  let label;
  if (station.freeSockets !== null) {
    [state, label] = [station.freeSockets > 0 ? 'free' : 'busy', `${station.freeSockets}/${station.totalSockets}`];
  } else if (!live) {
    [state, label] = ['unknown', `?/${station.totalSockets}`];
  } else if (live.checked >= station.totalSockets) {
    [state, label] = [live.free > 0 ? 'free' : 'busy', `${live.free}/${station.totalSockets}`];
  } else if (live.free > 0) {
    [state, label] = ['free', `${live.free}+/${station.totalSockets}`];
  } else {
    [state, label] = ['few', `0?/${station.totalSockets}`];
  }
  return `<div class="pin pin-${state}${fast}">${label}</div>`;
}

// Clusters made in the browser (from stations) look the same as the server's.
function markerClusterIcon(cluster) {
  let free = 0;
  let total = 0;
  const markers = cluster.getAllChildMarkers();
  for (const { station } of markers) {
    if (station.freeSockets === null) continue;
    free += station.freeSockets;
    total += station.totalSockets;
  }
  return clusterIcon(free, total, markers.length);
}

// Label = free sockets inside; colour = how scarce they are. Grey (labelled with the number of
// stations) when none of them has a live status. free/total cover only stations with a live status.
function clusterIcon(free, total, stations) {
  if (total === 0) {
    return divIcon(`<div class="cluster cluster-unknown" title="${stations} stations, no live status">${stations}</div>`);
  }
  const state = free === 0 ? 'busy' : free / total < 0.25 ? 'few' : 'free';
  return divIcon(`<div class="cluster cluster-${state}" title="${free} of ${total} sockets free">${free}</div>`);
}

const divIcon = (html) => L.divIcon({ html, className: '', iconSize: null });
