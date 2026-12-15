import assert from 'node:assert/strict';
import test from 'node:test';

import { YOUTUBE_ENABLED, isModuleHidden } from '../src/config/features.js';

test('YouTube is switched off in the HUB', () => {
  assert.equal(YOUTUBE_ENABLED, false);
});

test('only the YouTube-only modules are hidden', () => {
  assert.equal(isModuleHidden('intelligence'), true);
  assert.equal(isModuleHidden('quota_monitor'), true);
  for (const kept of ['schedule', 'connections', 'bulk_download', 'teleprompter', 'forge_max', 'top10', 'forge_7030', 'forge_5050', 'leads', 'vault']) {
    assert.equal(isModuleHidden(kept), false, kept);
  }
});

test('turning YouTube back on shows them again', () => {
  assert.equal(isModuleHidden('intelligence', true), false);
  assert.equal(isModuleHidden('quota_monitor', true), false);
});
