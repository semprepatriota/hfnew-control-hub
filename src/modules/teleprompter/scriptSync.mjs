// Script sync between devices. Same rule as the server: the newest edit of
// each script wins, and deletions travel as "tombstones" so other devices
// remove the script too. Pure functions, tested in Node.

export function toTombstone(script, now = Date.now()) {
  return { id: script.id, title: script.title || '', text: '', updatedAt: Math.max(now, (script.updatedAt || 0) + 1), deleted: true };
}

// Everything this device knows: live scripts plus local deletions. The
// untouched sample script of a fresh device is never sent, so devices do not
// pile up copies of it.
export function outgoingScripts(scripts, tombstones) {
  const byId = new Map();
  for (const item of [...tombstones, ...scripts]) {
    if (!item?.id || item.sample) continue;
    const current = byId.get(item.id);
    if (!current || (item.updatedAt || 0) > (current.updatedAt || 0)) {
      byId.set(item.id, {
        id: item.id,
        title: String(item.title || '').slice(0, 120),
        text: item.deleted ? '' : String(item.text || ''),
        updatedAt: Number(item.updatedAt) || 0,
        deleted: Boolean(item.deleted),
      });
    }
  }
  return [...byId.values()];
}

// Applies the server's merged list without losing edits made on this device
// while the request was in flight (those are newer and win; they go out on
// the next sync). Returns the new live list and the tombstones still needed.
export function applyServerScripts(localScripts, localTombstones, serverScripts) {
  const local = new Map(outgoingScripts(localScripts, localTombstones).map((item) => [item.id, item]));
  const result = new Map();
  for (const item of serverScripts || []) {
    const mine = local.get(item.id);
    result.set(item.id, mine && mine.updatedAt > item.updatedAt ? mine : item);
  }
  for (const [id, mine] of local) {
    if (!result.has(id)) result.set(id, mine);
  }
  const merged = [...result.values()].sort((a, b) => b.updatedAt - a.updatedAt);
  const localById = new Map(localScripts.map((item) => [item.id, item]));
  const live = merged.filter((item) => !item.deleted);
  // Keep the local sample only while there is nothing else to show.
  const samples = live.length ? [] : localScripts.filter((item) => item.sample);
  return {
    scripts: [...samples, ...merged]
      .filter((item) => !item.deleted)
      .map((item) => (item.sample ? item : { ...(localById.get(item.id) || {}), id: item.id, title: item.title, text: item.text, updatedAt: item.updatedAt })),
    // Keep only deletions the server has not recorded yet.
    tombstones: merged.filter((item) => item.deleted && !(serverScripts || []).some((s) => s.id === item.id && s.deleted)),
  };
}

export function sameScripts(a, b) {
  if (a.length !== b.length) return false;
  const byId = new Map(b.map((item) => [item.id, item]));
  return a.every((item) => {
    const other = byId.get(item.id);
    return other && other.updatedAt === item.updatedAt && other.text === item.text && other.title === item.title;
  });
}
