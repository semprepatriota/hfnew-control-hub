import { apiFetch, apiUrl } from '../../config/api.js';

async function parse(response) {
  const type = response.headers.get('content-type') || '';
  const data = type.includes('application/json') ? await response.json() : {};
  if (!response.ok) {
    const error = new Error(typeof data?.detail === 'string' ? data.detail : `Falha (HTTP ${response.status})`);
    error.status = response.status;
    throw error;
  }
  return data;
}

const json = (body) => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export async function passwordLogin(email, password) {
  // Plain fetch: no session exists yet.
  return parse(await fetch(apiUrl('/api/auth/password/login'), json({ email, password })));
}

export async function getMyPassword() {
  return parse(await apiFetch(apiUrl('/api/auth/password/me'), { cache: 'no-store', retries: 0 }));
}

export async function changeMyPassword(currentPassword, newPassword) {
  return parse(await apiFetch(apiUrl('/api/auth/password/change'), json({ current_password: currentPassword, new_password: newPassword })));
}

export async function getTeamPasswords() {
  return parse(await apiFetch(apiUrl('/api/auth/password/team'), { cache: 'no-store', retries: 0 }));
}

export async function setTemporaryPassword(email, temporaryPassword) {
  return parse(await apiFetch(apiUrl('/api/auth/password/team'), json({ email, temporary_password: temporaryPassword })));
}

export function generateTemporaryPassword() {
  const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789';
  const values = new Uint32Array(12);
  window.crypto.getRandomValues(values);
  const chars = Array.from(values, (value) => alphabet[value % alphabet.length]);
  return `${chars.slice(0, 4).join('')}-${chars.slice(4, 8).join('')}-${chars.slice(8).join('')}`;
}
