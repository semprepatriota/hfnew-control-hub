import assert from 'node:assert/strict';
import test from 'node:test';

import { applyServerScripts, outgoingScripts, sameScripts, toTombstone } from '../src/modules/teleprompter/scriptSync.mjs';

const s = (id, updatedAt, text = 'texto', extra = {}) => ({ id, title: id, text, updatedAt, ...extra });

test('outgoing list carries live scripts and deletions, newest wins', () => {
  const out = outgoingScripts([s('tp_a', 5), s('tp_b', 9)], [{ ...s('tp_a', 7), deleted: true }]);
  const byId = Object.fromEntries(out.map((item) => [item.id, item]));
  assert.equal(byId.tp_a.deleted, true);
  assert.equal(byId.tp_a.text, '');
  assert.equal(byId.tp_b.deleted, false);
});

test('tombstone is always newer than the script it deletes', () => {
  const tomb = toTombstone(s('tp_a', 5000), 100);
  assert.equal(tomb.deleted, true);
  assert.equal(tomb.updatedAt, 5001);
});

test('server copy replaces older local copy and adds scripts from other devices', () => {
  const result = applyServerScripts([s('tp_a', 1, 'velho')], [], [s('tp_a', 5, 'do celular'), s('tp_c', 3, 'novo do pc')]);
  assert.deepEqual(result.scripts.map((item) => [item.id, item.text]), [['tp_a', 'do celular'], ['tp_c', 'novo do pc']]);
  assert.deepEqual(result.tombstones, []);
});

test('edits made while the request was in flight are not lost', () => {
  const result = applyServerScripts([s('tp_a', 10, 'digitando agora')], [], [s('tp_a', 5, 'enviado antes')]);
  assert.equal(result.scripts[0].text, 'digitando agora');
});

test('server deletions remove the local script and confirmed tombstones are dropped', () => {
  const result = applyServerScripts([s('tp_a', 1)], [{ ...s('tp_b', 4), deleted: true }], [
    { ...s('tp_a', 3, ''), deleted: true },
    { ...s('tp_b', 4, ''), deleted: true },
  ]);
  assert.deepEqual(result.scripts, []);
  assert.deepEqual(result.tombstones, []);
});

test('pending local deletion survives until the server records it', () => {
  const result = applyServerScripts([], [{ ...s('tp_a', 9), deleted: true }], [s('tp_a', 2)]);
  assert.deepEqual(result.scripts, []);
  assert.equal(result.tombstones.length, 1);
});

test('sameScripts detects real changes only', () => {
  assert.ok(sameScripts([s('tp_a', 1)], [s('tp_a', 1)]));
  assert.ok(!sameScripts([s('tp_a', 1)], [s('tp_a', 2)]));
  assert.ok(!sameScripts([s('tp_a', 1)], []));
});

test('the untouched sample script never syncs and gives way to real scripts', () => {
  const sample = s('tp_sample', 1, 'exemplo', { sample: true });
  assert.deepEqual(outgoingScripts([sample], []), []);
  const fromServer = applyServerScripts([sample], [], [s('tp_real', 5, 'meu roteiro')]);
  assert.deepEqual(fromServer.scripts.map((item) => item.id), ['tp_real']);
  const emptyServer = applyServerScripts([sample], [], []);
  assert.deepEqual(emptyServer.scripts.map((item) => item.id), ['tp_sample']);
});
