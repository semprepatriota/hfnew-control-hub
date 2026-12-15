import assert from 'node:assert/strict';
import test from 'node:test';
import { webcrypto } from 'node:crypto';

const storage = new Map();
globalThis.window = {
  location: { hostname: 'app.hfnew.com.br' },
  localStorage: {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
  },
  crypto: webcrypto,
};

const calls = [];
function reply(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
}
let nextReply = () => reply(200, {});
globalThis.fetch = async (url, options = {}) => {
  calls.push({ url: String(url), options });
  return nextReply();
};

const api = await import('../src/components/Auth/passwordApi.js');

test('login posts e-mail and password to the password route without a stale token', async () => {
  storage.set('alliance_dark_auth_token', 'old');
  calls.length = 0;
  nextReply = () => reply(200, { success: true, auth_token: 'abc', must_change: true });
  const data = await api.passwordLogin('dono@hfnew.com.br', 'segredo-123');
  assert.equal(data.auth_token, 'abc');
  assert.equal(calls[0].url, 'https://api.hfnew.com.br/api/auth/password/login');
  assert.equal(calls[0].options.method, 'POST');
  assert.deepEqual(JSON.parse(calls[0].options.body), { email: 'dono@hfnew.com.br', password: 'segredo-123' });
  assert.equal(new Headers(calls[0].options.headers).get('Authorization'), null);
});

test('wrong password surfaces the server message and status', async () => {
  nextReply = () => reply(401, { detail: 'E-mail ou senha incorretos.' });
  await assert.rejects(api.passwordLogin('x@y.com', 'nope'), (error) => error.status === 401 && error.message === 'E-mail ou senha incorretos.');
});

test('missing backend (404) is reported with its status so the page can fall back to Google', async () => {
  nextReply = () => new Response('Not Found', { status: 404 });
  await assert.rejects(api.passwordLogin('x@y.com', 'nope'), (error) => error.status === 404);
});

test('change password sends the session token and both fields', async () => {
  storage.set('alliance_dark_auth_token', 'sessao');
  calls.length = 0;
  nextReply = () => reply(200, { success: true });
  await api.changeMyPassword('provisoria-1', 'nova-senha-2');
  assert.match(calls[0].url, /\/api\/auth\/password\/change$/);
  assert.equal(new Headers(calls[0].options.headers).get('Authorization'), 'Bearer sessao');
  assert.deepEqual(JSON.parse(calls[0].options.body), { current_password: 'provisoria-1', new_password: 'nova-senha-2' });
});

test('generated temporary passwords are long, readable and different each time', () => {
  const first = api.generateTemporaryPassword();
  const second = api.generateTemporaryPassword();
  assert.match(first, /^[A-Za-z2-9]{4}-[A-Za-z2-9]{4}-[A-Za-z2-9]{4}$/);
  assert.doesNotMatch(first, /[0O1lI]/);
  assert.notEqual(first, second);
});
