// Persistent "last known answer" cache for API reads (stale-while-revalidate).
// Every successful GET is kept here, per signed-in account, in IndexedDB. On the next visit pages draw that copy at once
// and refresh it in the background, so the library, a book's chapters or an audiobook appear instantly even while a
// sleeping free-tier server is still waking up. Entries are loaded into memory at startup, so a lookup is synchronous.

const DB_NAME = 'readvibe-swr';
const STORE = 'reads';
const MAX_BYTES = 40 * 1024 * 1024; // keep the most recently used ~40 MB
const MAX_ENTRY = 8 * 1024 * 1024;

const mem = new Map(); // key -> { at, data, size }
let scope = '';
let dbp = null;

const idb = () => {
  if (dbp) return dbp;
  dbp = new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(STORE);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch { resolve(null); }
  });
  return dbp;
};

const tx = async (mode, fn) => {
  const db = await idb();
  if (!db) return undefined;
  return new Promise((resolve) => {
    try {
      const t = db.transaction(STORE, mode);
      const out = fn(t.objectStore(STORE));
      t.oncomplete = () => resolve(out?.result);
      t.onerror = () => resolve(undefined);
      t.onabort = () => resolve(undefined);
    } catch { resolve(undefined); }
  });
};

/** The account the cache belongs to: the JWT's subject, so a refreshed token keeps the same cache. */
export function scopeOf(token) {
  if (!token) return '';
  try { return JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).sub || token.slice(-16); } catch { return token.slice(-16); }
}

/** Load this account's entries into memory (and drop other accounts'). Resolves when peeks can be answered. */
export const ready = { promise: Promise.resolve(), done: false };
export function boot(token) {
  scope = scopeOf(token);
  mem.clear();
  ready.done = false;
  ready.promise = (async () => {
    const db = await idb();
    if (!db) { ready.done = true; return; }
    await new Promise((resolve) => {
      try {
        const t = db.transaction(STORE, 'readwrite');
        const store = t.objectStore(STORE);
        const req = store.openCursor();
        req.onsuccess = () => {
          const cur = req.result;
          if (!cur) return;
          const v = cur.value;
          if (v && v.scope === scope) mem.set(v.key, { at: v.at, data: v.data, size: v.size || 0 });
          else cur.delete();
          cur.continue();
        };
        t.oncomplete = resolve;
        t.onerror = resolve;
        t.onabort = resolve;
      } catch { resolve(); }
    });
    ready.done = true;
  })();
  return ready.promise;
}

let trimTimer = null;
const trim = () => {
  clearTimeout(trimTimer);
  trimTimer = setTimeout(() => {
    let total = 0;
    mem.forEach((v) => { total += v.size; });
    if (total <= MAX_BYTES) return;
    const oldest = [...mem.entries()].sort((a, b) => a[1].at - b[1].at);
    const drop = [];
    for (const [k, v] of oldest) {
      if (total <= MAX_BYTES * 0.8) break;
      total -= v.size;
      drop.push(k);
      mem.delete(k);
    }
    tx('readwrite', (s) => drop.forEach((k) => s.delete(`${scope}|${k}`)));
  }, 2000);
};

/** Remember a fresh answer. */
export function put(key, data) {
  if (!scope || data === undefined) return;
  let json;
  try { json = JSON.stringify(data); } catch { return; }
  if (json.length > MAX_ENTRY) return;
  const entry = { at: Date.now(), data, size: json.length };
  mem.set(key, entry);
  const s = scope;
  tx('readwrite', (st) => st.put({ key, scope: s, at: entry.at, size: entry.size, data }, `${s}|${key}`));
  trim();
}

/** The last known answer for `key`, however old (a structured copy, so callers may mutate it). */
export function peek(key) {
  const hit = mem.get(key);
  if (!hit) return undefined;
  return hit.data && typeof hit.data === 'object' ? structuredClone(hit.data) : hit.data;
}

/** Forget one key (e.g. a document that was deleted) or everything starting with a prefix. */
export function drop(prefix) {
  const gone = [...mem.keys()].filter((k) => k === prefix || k.startsWith(prefix));
  gone.forEach((k) => mem.delete(k));
  if (gone.length) tx('readwrite', (s) => gone.forEach((k) => s.delete(`${scope}|${k}`)));
}

/** Sign-out: nothing of this account stays on the device. */
export function wipe() {
  mem.clear();
  tx('readwrite', (s) => s.clear());
}
