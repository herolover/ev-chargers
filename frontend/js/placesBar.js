// UI for places: the bottom bar and the popup of a place marker.
//   signed in:      ◎ Me · Home · Work · + · account
//   signed out:     ◎ Me · Sign in to save places
//   sign-in off:    ◎ Me

export const ME = 'me';

/**
 * @param {HTMLElement} element
 * @param {{onSelect: (id: string|number) => void, onAdd: () => void, onSignIn: () => void, onAccount: () => void}} handlers
 *   onAdd toggles "pick a point" mode
 * @returns {(view: {places: Array, activeId: string|number, picking: boolean, account: Object|null}) => void} render
 */
export function createPlacesBar(element, { onSelect, onAdd, onSignIn, onAccount }) {
  const actions = { add: onAdd, signIn: onSignIn, account: onAccount };
  const placeIds = new Map(); // button -> place id (keeps numeric ids numeric)
  element.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    if (button.dataset.action) actions[button.dataset.action]();
    else onSelect(placeIds.get(button));
  });

  return function render({ places, activeId, picking, account }) {
    placeIds.clear();
    const chip = (label, id) => {
      const button = makeButton(label, { pressed: id === activeId });
      placeIds.set(button, id);
      return button;
    };
    const buttons = [chip('◎ Me', ME)];
    if (account?.user) {
      buttons.push(
        ...places.map((place) => chip(place.name, place.id)),
        makeButton(picking ? '✕ Cancel' : '+', { action: 'add', pressed: picking, className: 'chip-add',
          label: picking ? 'Cancel adding a place' : 'Add a place' }),
        makeButton(initial(account.user), { action: 'account', className: 'chip-account',
          label: `Signed in as ${account.user.email}` }),
      );
    } else if (account?.authEnabled) {
      buttons.push(makeButton('Sign in to save places', { action: 'signIn' }));
    }
    element.replaceChildren(...buttons);
  };
}

/** Popup content for a place marker on the map, with a button to remove the place. */
export function placePopup(place, onRemove) {
  const container = document.createElement('div');
  container.className = 'place-popup';
  const label = document.createElement('div');
  const name = document.createElement('strong');
  name.textContent = place.name;
  const hint = document.createElement('p');
  hint.className = 'place-popup-hint';
  hint.textContent = 'Hold the pin to move it';
  label.append(name, hint);
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'button button-danger';
  remove.textContent = 'Remove place';
  remove.addEventListener('click', () => onRemove(place));
  container.append(label, remove);
  return container;
}

function makeButton(text, { action, pressed = false, className = '', label } = {}) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `chip ${className}`.trim();
  button.textContent = text;
  button.setAttribute('aria-pressed', pressed);
  if (action) button.dataset.action = action;
  if (label) button.setAttribute('aria-label', label);
  return button;
}

function initial(user) {
  return (user.name || user.email).trim()[0].toUpperCase();
}
