// Who is signed in. The session itself is an HttpOnly cookie that page scripts never see.

export const LOGIN_URL = '/auth/login';

/** @returns {Promise<{authEnabled: boolean, user: {email: string, name: string|null}|null}>} */
export async function fetchAccount() {
  const res = await fetch('/api/me', { cache: 'no-store' });
  if (!res.ok) throw new Error(`account request failed (${res.status})`);
  return res.json();
}

export async function signOut() {
  await fetch('/auth/logout', { method: 'POST' });
}
