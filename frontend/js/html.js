// Makes text safe to put inside HTML (operator names and place names come from outside the code).
export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}
