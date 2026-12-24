// ─── Offline library (IndexedDB) ─────────────────────────────────────────────
// Stores complete reading packages (chapters, highlights, bookmarks) so documents
// stay readable without a connection.

const DB_NAME = 'readvibe-offline';
const STORE = 'documents';
const ASSETS = 'assets'; // pictures, keyed "<document>:<asset>"
let dbPromise = null;

function open() {
  if (!('indexedDB' in window)) return Promise.reject(new Error('Offline storage is not supported in this browser'));
  if (!dbPromise) {
    dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 2);
      req.onupgradeneeded = (e) => {
        if (e.oldVersion < 1) req.result.createObjectStore(STORE, { keyPath: 'id' });
        if (e.oldVersion < 2) req.result.createObjectStore(ASSETS);
      };
      req.onsuccess = () => {
        req.result.onversionchange = () => { req.result.close(); dbPromise = null; }; // a newer version of the app opened in another tab
        resolve(req.result);
      };
      req.onerror = () => { dbPromise = null; reject(req.error); };
    });
  }
  return dbPromise;
}

const assetsOf = (id) => IDBKeyRange.bound(`${id}:`, `${id}:\uffff`);

async function tx(mode, fn, name = STORE) {
  const db = await open();
  return new Promise((resolve, reject) => {
    const t = db.transaction(name, mode);
    const store = t.objectStore(name);
    const result = fn(store);
    t.oncomplete = () => resolve(result?.result ?? result);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error || new Error('This device has no room left for offline books'));
  });
}

export const offline = {
  async save(pkg) {
    const record = { id: pkg.document.id, savedAt: new Date().toISOString(), ...pkg };
    await tx('readwrite', (s) => s.put(record));
    return record;
  },
  async get(id) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const req = db.transaction(STORE).objectStore(STORE).get(id);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
  },
  async list() {
    const db = await open();
    return new Promise((resolve, reject) => {
      const req = db.transaction(STORE).objectStore(STORE).getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => reject(req.error);
    });
  },
  /** A saved picture as a Blob, or null. */
  async asset(docId, assetId) {
    if (!('indexedDB' in window)) return null;
    const db = await open();
    return new Promise((resolve, reject) => {
      const req = db.transaction(ASSETS).objectStore(ASSETS).get(`${docId}:${assetId}`);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
  },
  saveAsset: (docId, assetId, blob) => tx('readwrite', (s) => s.put(blob, `${docId}:${assetId}`), ASSETS),
  async remove(id) {
    await tx('readwrite', (s) => s.delete(assetsOf(id)), ASSETS);
    return tx('readwrite', (s) => s.delete(id));
  },
  async clear() {
    await tx('readwrite', (s) => s.clear(), ASSETS);
    return tx('readwrite', (s) => s.clear());
  },
  assetBytes: async () => {
    const db = await open();
    return new Promise((resolve, reject) => {
      let bytes = 0;
      const req = db.transaction(ASSETS).objectStore(ASSETS).openCursor();
      req.onsuccess = () => { const cur = req.result; if (!cur) { resolve(bytes); return; } bytes += cur.value.size || 0; cur.continue(); };
      req.onerror = () => reject(req.error);
    });
  },
  async usage() {
    const items = await offline.list().catch(() => []);
    const bytes = items.reduce((sum, i) => sum + JSON.stringify(i).length * 2, 0) + await offline.assetBytes().catch(() => 0);
    let quota = null;
    try {
      const est = await navigator.storage?.estimate?.();
      quota = est?.quota ?? null;
    } catch { /* not supported */ }
    return { count: items.length, bytes, quota };
  },
};
