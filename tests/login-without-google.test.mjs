import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

for (const page of ['DashboardLogin.jsx', 'AccessDenied.jsx']) {
  test(`${page} has no Google sign-in`, () => {
    const source = readFileSync(new URL(`../src/components/Pages/${page}`, import.meta.url), 'utf8');
    assert.doesNotMatch(source, /auth\/google\/login/);
    assert.doesNotMatch(source, /Entrar com Google/);
  });
}

test('the login page signs in with e-mail and password', () => {
  const source = readFileSync(new URL('../src/components/Pages/DashboardLogin.jsx', import.meta.url), 'utf8');
  assert.match(source, /passwordLogin\(/);
  assert.match(source, /type="password"/);
});
