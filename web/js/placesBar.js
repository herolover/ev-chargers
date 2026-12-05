// UI for places: the bottom bar ("Me", saved places, "+") and the popup of a place marker.

export const ME = 'me';

/**
 * @param {HTMLElement} element
 * @param {{onSelect: (id: string) => void, onAdd: () => void}} handlers  onAdd toggles "pick a point" mode
 * @returns {(places: import('./places.js').Place[], activeId: string, picking: boolean) => void} render
 */
export function createPlacesBar(element, { onSelect, onAdd }) {
  element.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    if (button.dataset.add) onAdd();
    else onSelect(button.dataset.id);
  });

  return function render(places, activeId, picking) {
    element.replaceChildren(
      chip('◎ Me', ME, activeId),
      ...places.map((place) => chip(place.name, place.id, activeId)),
      addButton(picking),
    );
  };
}

/** Popup content for a place marker on the map, with a button to remove the place. */
export function placePopup(place, onRemove) {
  const container = document.createElement('div');
  const name = document.createElement('strong');
  name.textContent = place.name;
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'button button-danger';
  remove.textContent = 'Remove place';
  remove.addEventListener('click', () => onRemove(place));
  container.append(name, remove);
  container.className = 'place-popup';
  return container;
}

function chip(label, id, activeId) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'chip';
  button.dataset.id = id;
  button.textContent = label;
  button.setAttribute('aria-pressed', id === activeId);
  return button;
}

function addButton(picking) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'chip chip-add';
  button.dataset.add = 'true';
  button.textContent = picking ? '✕ Cancel' : '+';
  button.setAttribute('aria-pressed', picking);
  button.setAttribute('aria-label', picking ? 'Cancel adding a place' : 'Add a place');
  return button;
}
