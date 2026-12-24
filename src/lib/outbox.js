// ─── Outbox: changes made without a connection ────────────────────────────────
// Highlights, notes, bookmarks and the reading position are written here first when the server cannot be reached, shown at
// once, and sent in the order they were made when the connection is back. New items carry an id chosen on this device, so a
// change that did arrive before the connection broke is never stored twice. Edits carry the time they were made: the newest wins.

const DB_NAME = 'readvibe-outbox';
const STORE = 'changes';
const UNREACHABLE = new Set([0, 502, 503, 504]);
const MAX_TRIES = 5; // for a server that answers with an error every time

export const newId = () => [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, '0')).join('');
export const unreachable = (err) => err?.name === 'ApiError' && UNREACHABLE.has(err.status);

/** IndexedDB when there is one; otherwise the changes live as long as the page. */
export function browserStorage() {
  let db = null;
  const open = () => (db ||= new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: 'n' });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => { db = null; reject(req.error); };
  }));
  const run = async (mode, fn) => {
    const t = (await open()).transaction(STORE, mode);
    const req = fn(t.objectStore(STORE));
    return new Promise((resolve, reject) => { t.oncomplete = () => resolve(req.result); t.onerror = () => reject(t.error); t.onabort = () => reject(t.error); });
  };
  return { all: () => run('readonly', (s) => s.getAll()), put: (op) => run('readwrite', (s) => s.put(op)), remove: (n) => run('readwrite', (s) => s.delete(n)) };
}

/**
 * `send(op)` performs one change on the server; `account()` names who is signed in, so changes never reach another account.
 * A change: {n, account, kind: 'highlight'|'bookmark'|'note'|'progress', action: 'create'|'update'|'remove', id, doc, method, path, body, item, at, tries}
 */
export function createOutbox({ send, account, storage, onSynced = () => {}, isOnline = () => navigator.onLine !== false }) {
  let ops = [];
  let last = 0;
  let flushing = null;
  const listeners = new Set();
  const mine = () => ops.filter((o) => o.account === account());
  const changed = () => listeners.forEach((fn) => fn(mine().length));

  const load = async () => {
    const stored = await storage.all().catch(() => []);
    const known = new Set(ops.map((o) => o.n));
    ops = [...stored.filter((o) => !known.has(o.n)), ...ops].sort((a, b) => a.n - b.n);
    last = Math.max(last, ...ops.map((o) => o.n));
    changed();
  };
  const ready = load();

  const drop = async (op) => { ops = ops.filter((o) => o.n !== op.n); await storage.remove(op.n).catch(() => {}); };

  const queue = async (change) => {
    if (change.kind === 'progress') for (const old of mine().filter((o) => o.kind === 'progress' && o.doc === change.doc)) await drop(old); // only the latest place matters
    last = Math.max(last + 1, Date.now()); // also the order, and unique across reloads
    const op = { ...change, n: last, account: account(), tries: 0 };
    ops.push(op);
    changed();
    await storage.put(op); // a full or blocked store must be reported, not hidden
    return op;
  };

  const flushNow = async () => {
    await load(); // another tab may have added or sent some
    let sent = 0;
    const refused = [];
    for (const op of mine()) {
      try {
        await send(op);
        sent += 1;
        await drop(op);
      } catch (err) {
        if (unreachable(err) || err?.status === 401 || err?.status === 429) break; // try again later, in the same order
        if (err?.status === 404 && op.action === 'remove') { await drop(op); continue; } // already gone
        if (err?.status >= 500 || err?.status == null) {
          op.tries += 1;
          if (op.tries < MAX_TRIES) { await storage.put(op).catch(() => {}); break; }
        }
        refused.push(op); // the book was deleted elsewhere, or the server will not take it
        await drop(op);
      }
    }
    changed();
    if (sent || refused.length) onSynced({ sent, refused });
  };
  const flush = () => (flushing ||= (async () => {
    await ready;
    if (!mine().length || !isOnline()) return;
    if (globalThis.navigator?.locks) await navigator.locks.request('rv-outbox', flushNow); else await flushNow();
  })().finally(() => { flushing = null; }));

  return {
    ready,
    flush,
    count: () => mine().length,
    subscribe: (fn) => { listeners.add(fn); return () => listeners.delete(fn); },
    /** Send a change now, or keep it for later when the server is out of reach. Resolves with the server's answer or with `change.item`. */
    async write(change) {
      await ready;
      const at = new Date().toISOString();
      const op = { ...change, at };
      if (isOnline() && !mine().length) {
        try { return await send(op); } catch (err) { if (!unreachable(err)) throw err; }
      }
      await queue(op);
      if (isOnline()) flush();
      return change.item;
    },
    /** A list from the server (or an older copy) with the waiting changes applied to it. */
    apply(kind, list, doc) {
      let out = list || [];
      for (const o of mine()) {
        if (o.kind !== kind || (doc && o.doc && o.doc !== doc)) continue;
        if (o.action === 'create') out = out.some((x) => x.id === o.id) ? out : kind === 'note' ? [o.item, ...out] : [...out, o.item];
        else if (o.action === 'update') out = out.map((x) => (x.id === o.id ? { ...x, ...o.patch } : x));
        else out = out.filter((x) => x.id !== o.id);
      }
      return out;
    },
    /** The reading position waiting to be sent for a document, if any. */
    place: (doc) => mine().find((o) => o.kind === 'progress' && o.doc === doc)?.body || null,
  };
}
