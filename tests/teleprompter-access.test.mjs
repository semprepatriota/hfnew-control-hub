import assert from 'node:assert/strict';
import test from 'node:test';

import { canUseTeleprompter } from '../src/modules/teleprompter/access.mjs';

test('owner always has access', () => {
  assert.equal(canUseTeleprompter(null, { modules: { teleprompter: true } }), true);
});

test('before the backend package is installed, every workspace keeps access', () => {
  assert.equal(canUseTeleprompter({ dashboard: true }, { modules: { top10: true } }), true);
  assert.equal(canUseTeleprompter({ dashboard: true }, null), true);
});

test('after installation, only workspaces with the module enabled', () => {
  const status = { modules: { teleprompter: true } };
  assert.equal(canUseTeleprompter({ teleprompter: true }, status), true);
  assert.equal(canUseTeleprompter({ teleprompter: false }, status), false);
  assert.equal(canUseTeleprompter({ dashboard: true }, status), false);
});
