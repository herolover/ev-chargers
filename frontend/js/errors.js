// Classic script, loaded before everything else: if the app fails to start (a script that didn't load,
// an error in a module), say so in the status pill instead of leaving "Loading chargers…" forever.
window.addEventListener('error', (event) => {
  const target = event.target;
  const failedFile = target instanceof HTMLScriptElement || target instanceof HTMLLinkElement;
  if (target !== window && !failedFile) return; // e.g. a map tile that didn't load: not fatal
  const status = document.getElementById('status');
  status.textContent = failedFile
    ? `Couldn't load ${target.src || target.href}`
    : `Error: ${event.message} (${String(event.filename).split('/').pop()}:${event.lineno})`;
  status.classList.add('error');
}, true);
