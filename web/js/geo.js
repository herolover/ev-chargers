// The user's position and distance helpers.

let current = null;

export const getPosition = () => current;

// Keeps calling onChange as the user moves. onError gets a human-readable message.
export function watchPosition(onChange, onError) {
  const problem = unavailableReason();
  if (problem) return onError(problem);
  navigator.geolocation.watchPosition(
    ({ coords }) => {
      current = { lat: coords.latitude, lon: coords.longitude };
      onChange(current);
    },
    (err) => onError(errorMessage(err)),
    { maximumAge: 30_000 },
  );
}

function unavailableReason() {
  if (!window.isSecureContext) return 'Location needs HTTPS: open the app via an https:// address';
  if (!navigator.geolocation) return 'This browser has no location support';
  return null;
}

function errorMessage(err) {
  if (err.code === err.PERMISSION_DENIED) return 'Location blocked: allow it for this site in your browser settings';
  if (err.code === err.TIMEOUT) return 'Location timed out, try again';
  return 'Location unavailable';
}

export function distanceKm(a, b) {
  const rad = (deg) => (deg * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLon = rad(b.lon - a.lon);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(h));
}

export function formatDistance(km) {
  if (km < 1) return `${Math.max(50, Math.round((km * 1000) / 50) * 50)} m`;
  if (km < 10) return `${km.toFixed(1)} km`;
  return `${Math.round(km)} km`;
}
