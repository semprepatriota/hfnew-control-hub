import assert from 'node:assert/strict';
import test from 'node:test';

import { nextTakeNumber, sortTakes, takeMetadata } from '../src/modules/teleprompter/takeStore.mjs';

test('take numbers keep counting after deletions', () => {
  assert.equal(nextTakeNumber([]), 1);
  assert.equal(nextTakeNumber([{ number: 1 }, { number: 4 }]), 5);
  assert.equal(nextTakeNumber([{ number: 'x' }]), 1);
});

test('starred takes come first, then the newest', () => {
  const sorted = sortTakes([
    { id: 'old', createdAt: 1 },
    { id: 'star-old', createdAt: 2, starred: true },
    { id: 'new', createdAt: 9 },
    { id: 'star-new', createdAt: 5, starred: true },
  ]);
  assert.deepEqual(sorted.map((take) => take.id), ['star-new', 'star-old', 'new', 'old']);
});

test('take metadata never carries the video data', () => {
  const meta = takeMetadata({ id: 't', blob: { size: 9 }, url: 'blob:x', size: 9, number: 2 });
  assert.deepEqual(meta, { id: 't', size: 9, number: 2 });
});
