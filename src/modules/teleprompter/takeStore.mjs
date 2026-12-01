// Recorded takes, kept on this device in IndexedDB (it holds large video
// files, unlike localStorage). Every function fails soft: when the browser
// blocks storage the teleprompter keeps working with in-memory takes only.

const DB_NAME = 'hf_teleprompter';
const DB_VERSION = 1;
const STORE = 'takes';

// ---------- Pure helpers (tested in Node) ----------

export function nextTakeNumber(takes) {
  return takes.reduce((max, take) => Math.max(max, Number(take.number) || 0), 0) + 1;
}

// Starred takes first, then newest first.
export function sortTakes(takes) {
  return [...takes].sort((a, b) => (
    Number(Boolean(b.starred)) - Number(Boolean(a.starred))
    || (Number(b.createdAt) || 0) - (Number(a.createdAt) || 0)
  ));
}

export function takeMetadata(take) {
  const { blob, url, ...rest } = take;
  return rest;
}

// ---------- IndexedDB ----------

let dbPromise = null;

function openDb() {
  if (typeof indexedDB === 'undefined') return Promise.reject(new Error('IndexedDB indisponível'));
  if (!dbPromise) {
    dbPromise = new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains(STORE)) {
          const store = db.createObjectStore(STORE, { keyPath: 'id' });
          store.createIndex('scriptId', 'scriptId', { unique: false });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error('Banco de gravações bloqueado por outra aba'));
    }).catch((error) => {
      dbPromise = null;
      throw error;
    });
  }
  return dbPromise;
}

function run(mode, action) {
  return openDb().then((db) => new Promise((resolve, reject) => {
    const transaction = db.transaction(STORE, mode);
    const store = transaction.objectStore(STORE);
    let result;
    const request = action(store);
    if (request) request.onsuccess = () => { result = request.result; };
    transaction.oncomplete = () => resolve(result);
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error || new Error('Gravação não salva'));
  }));
}

export function newTakeId() {
  return `take_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

export function saveTake(take) {
  return run('readwrite', (store) => store.put(take));
}

export function updateTakeMeta(id, patch) {
  return openDb().then((db) => new Promise((resolve, reject) => {
    const transaction = db.transaction(STORE, 'readwrite');
    const store = transaction.objectStore(STORE);
    const request = store.get(id);
    request.onsuccess = () => {
      if (request.result) store.put({ ...request.result, ...patch });
    };
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error);
  }));
}

export function deleteTake(id) {
  return run('readwrite', (store) => store.delete(id));
}

// Metadata only (no video data) for the list; the blob is loaded on demand.
export function listTakes(scriptId) {
  return openDb().then((db) => new Promise((resolve, reject) => {
    const transaction = db.transaction(STORE, 'readonly');
    const index = transaction.objectStore(STORE).index('scriptId');
    const items = [];
    const request = index.openCursor(IDBKeyRange.only(scriptId));
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      items.push(takeMetadata(cursor.value));
      cursor.continue();
    };
    transaction.oncomplete = () => resolve(items);
    transaction.onerror = () => reject(transaction.error);
  }));
}

export function loadTake(id) {
  return run('readonly', (store) => store.get(id));
}

export function deleteTakesForScript(scriptId) {
  return openDb().then((db) => new Promise((resolve, reject) => {
    const transaction = db.transaction(STORE, 'readwrite');
    const request = transaction.objectStore(STORE).index('scriptId').openKeyCursor(IDBKeyRange.only(scriptId));
    request.onsuccess = () => {
      const cursor = request.result;
      if (!cursor) return;
      transaction.objectStore(STORE).delete(cursor.primaryKey);
      cursor.continue();
    };
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error);
  }));
}

export async function storageEstimate() {
  try {
    const estimate = await navigator.storage?.estimate?.();
    return estimate ? { usage: estimate.usage || 0, quota: estimate.quota || 0 } : null;
  } catch {
    return null;
  }
}

export async function requestPersistentStorage() {
  try {
    if (navigator.storage?.persisted && await navigator.storage.persisted()) return true;
    return Boolean(await navigator.storage?.persist?.());
  } catch {
    return false;
  }
}
