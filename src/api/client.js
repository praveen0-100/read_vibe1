import { withStyle } from '../lib/narrationStyle';
import * as swr from '../lib/swrCache';
import { createSseParser } from '../lib/sse';
import { browserStorage, createOutbox, newId, unreachable } from '../lib/outbox';

// ─── ReadVibe API client ──────────────────────────────────────────────────────
// Thin, typed-error wrapper around fetch. Every request carries the JWT; a 401
// clears the session and notifies the app so it can route to the login screen.

// Deployed builds talk to the API host directly: the Vercel rewrite adds a hop and gives up before a sleeping free-tier
// API has finished waking. Local dev keeps the same-origin `/api` proxy from vite.config.js.
const DEPLOYED_API = 'https://readvibe-api.onrender.com/api';
const isLocalHost = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(window.location.hostname);
export const API_BASE = (import.meta.env.VITE_API_URL || (import.meta.env.PROD && !isLocalHost ? DEPLOYED_API : '/api')).replace(/\/$/, '');
const TOKEN_KEY = 'rv.token';

export class ApiError extends Error {
  constructor(message, status = 0, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
  get isNetwork() { return this.status === 0; }
}

let unauthorizedHandler = null;
export const onUnauthorized = (fn) => { unauthorizedHandler = fn; };

// ─── Server wake-up status ────────────────────────────────────────────────────
// Free hosting puts the API to sleep when idle; the first request can take ~30 s. While we retry, the UI can say so.
let waking = false;
const wakeListeners = new Set();
const setWaking = (v) => { if (v !== waking) { waking = v; wakeListeners.forEach((fn) => fn(v)); } };
export const isWaking = () => waking;
export const onWaking = (fn) => { wakeListeners.add(fn); return () => wakeListeners.delete(fn); };

const sleep = (ms, signal) => new Promise((resolve, reject) => {
  const t = setTimeout(resolve, ms);
  signal?.addEventListener('abort', () => { clearTimeout(t); reject(new DOMException('Aborted', 'AbortError')); }, { once: true });
});
const RETRY_STATUS = new Set([502, 503, 504]);
const RETRY_DELAYS = [1200, 2500, 4000, 6000, 8000, 10000]; // ≈ 32 s of patience in total
const ATTEMPT_TIMEOUT = 25000;

/** Ask the API to wake up ahead of time (called as soon as the app loads). */
let warmPromise = null;
export const warmUp = () => (warmPromise ||= request('/health', { retry: true }).then(() => true, () => { warmPromise = null; return false; }));

const REFRESH_KEY = 'rv.refresh';
const MEDIA_KEY = 'rv.media';
const EXPIRY_KEY = 'rv.exp'; // when the access token lapses, on THIS device's clock (lifetime counted from receipt, so a wrong clock can't cause refresh loops)
const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
};
const jwtClaims = (token) => { try { return JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))); } catch { return null; } };

export const tokenStore = {
  get: () => store.get(TOKEN_KEY),
  getRefresh: () => store.get(REFRESH_KEY),
  getMedia: () => store.get(MEDIA_KEY),
  set: (t) => {
    const before = swr.scopeOf(tokenStore.get());
    store.set(TOKEN_KEY, t);
    if (swr.scopeOf(t) !== before) { invalidateCache(); swr.boot(t); } // another account: its own cache
  },
  /** Keep everything a sign-in or refresh returned: access, media and refresh tokens. */
  setSession: (res) => {
    tokenStore.set(res.access_token);
    if (res.refresh_token) store.set(REFRESH_KEY, res.refresh_token);
    if (res.media_token) store.set(MEDIA_KEY, res.media_token);
    const c = jwtClaims(res.access_token);
    store.set(EXPIRY_KEY, c?.exp && c?.iat ? String(Date.now() + (c.exp - c.iat) * 1000) : null);
  },
  /** True when the access token has under `seconds` left (or is already past). Unknown expiry counts as fine: a 401 will say so. */
  expiring: (seconds = 45) => { const at = Number(store.get(EXPIRY_KEY)); return !!at && at - Date.now() < seconds * 1000; },
  clear: () => {
    invalidateCache(); swr.wipe(); swr.boot(null);
    [TOKEN_KEY, REFRESH_KEY, MEDIA_KEY, EXPIRY_KEY].forEach((k) => store.set(k, null));
  },
};
swr.boot(tokenStore.get());

// Calls that run while signed out (or that are themselves part of signing in/out): a 401 here is an answer, not an expired session.
const ANONYMOUS = new Set(['/auth/login', '/auth/google', '/auth/refresh', '/auth/2fa/verify', '/auth/register', '/auth/demo', '/auth/logout', '/auth/password/forgot', '/auth/password/reset', '/auth/email/verify']);

/**
 * Trade the refresh token for a new access token. One at a time (several requests fail together), and across tabs through a
 * Web Lock so two tabs never spend the same refresh token. Resolves 'ok', 'ended' (the server refused: sign in again) or
 * 'unreachable' (offline or the API is waking up: keep the session and try again later).
 */
let refreshing = null;
export function refreshSession() {
  return (refreshing ||= (async () => {
    const attempt = async () => {
      const refresh = tokenStore.getRefresh();
      if (!refresh) return 'ended';
      try {
        tokenStore.setSession(await request('/auth/refresh', { method: 'POST', body: { refresh_token: refresh }, retry: true }));
        return 'ok';
      } catch (err) { return err.status === 401 || err.status === 422 ? 'ended' : 'unreachable'; }
    };
    if (!navigator.locks) return attempt();
    const seen = tokenStore.get();
    return navigator.locks.request('rv-refresh', async () => (tokenStore.get() !== seen && !tokenStore.expiring() ? 'ok' : attempt())); // another tab just did it
  })().finally(() => { refreshing = null; }));
}

function authHeaders(extra = {}) {
  const token = tokenStore.get();
  return token ? { Authorization: `Bearer ${token}`, ...extra } : extra;
}

async function parseError(res) {
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  const detail = data?.detail;
  const message = typeof detail === 'string' ? detail
    : res.status === 429 ? 'Too many requests — please wait a moment.'
    : res.status >= 500 ? 'The server had a problem. Please try again.'
    : res.status === 405 ? 'The ReadVibe API route is not configured correctly. Redeploy the app with its API server connected.'
    : res.status === 404 ? 'The ReadVibe API endpoint was not found. Check that the deployed app is connected to the correct API server.'
    : `Request failed (${res.status})`;
  return new ApiError(message, res.status, data);
}

export async function request(path, { method = 'GET', body, query, signal, raw = false, retry, headers: extraHeaders, retried = false } = {}) {
  if (peeking) return new Peek(false); // a cache peek never touches the network
  if (!ANONYMOUS.has(path) && tokenStore.get() && tokenStore.expiring()) await refreshSession(); // renew just before it lapses, not after a failed call
  const url = new URL(`${API_BASE}${path}`, window.location.origin);
  if (query) Object.entries(query).forEach(([k, v]) => v !== undefined && v !== null && v !== '' && url.searchParams.set(k, v));
  const isForm = body instanceof FormData;
  // Reads, and the sign-in calls (the server never processed them if it was still asleep), are safe to retry.
  const canRetry = retry ?? (method === 'GET' || path.startsWith('/auth/'));
  let res;
  for (let attempt = 0; ; attempt++) {
    const timeout = new AbortController();
    const timer = setTimeout(() => timeout.abort(), isForm || path.includes('/export') ? 0x7fffffff : ATTEMPT_TIMEOUT * (canRetry ? 1 : 3));
    const onAbort = () => timeout.abort();
    signal?.addEventListener('abort', onAbort, { once: true });
    let failure = null;
    try {
      res = await fetch(url, {
        method,
        signal: timeout.signal,
        headers: authHeaders({ ...(body && !isForm ? { 'Content-Type': 'application/json' } : {}), ...extraHeaders }),
        body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      });
      if (!RETRY_STATUS.has(res.status)) { setWaking(false); break; }
      failure = res;
    } catch (err) {
      if (signal?.aborted) throw err; // the caller cancelled — not a failure
      failure = err;
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
    }
    if (!canRetry || attempt >= RETRY_DELAYS.length || navigator.onLine === false) { // without a connection there is nothing to wait for
      setWaking(false);
      if (failure instanceof Response) { res = failure; break; }
      if (navigator.onLine === false) throw new ApiError('You’re offline. This needs a connection.', 0);
      throw new ApiError('The ReadVibe server isn’t responding right now. It may be waking up — please try again in a few seconds.', 0);
    }
    setWaking(true);
    await sleep(RETRY_DELAYS[attempt], signal);
  }
  if (res.status === 401 && !ANONYMOUS.has(path)) {
    if (!retried) {
      const outcome = await refreshSession();
      if (outcome === 'ok') return request(path, { method, body, query, signal, raw, retry, headers: extraHeaders, retried: true });
      if (outcome === 'unreachable') throw new ApiError('Couldn’t reach the server to renew your session. Check your connection and try again.', 0);
    }
    tokenStore.clear();
    unauthorizedHandler?.();
  }
  if (!res.ok) throw await parseError(res);
  if (raw) return res;
  if (res.status === 204) return null;
  const type = res.headers.get('content-type') || '';
  return type.includes('application/json') ? res.json() : res.text();
}

/**
 * POST that is answered with server-sent events: calls `onEvent` for each one, in order, and resolves with the last ("done") event.
 * Aborting `signal` stops reading at once and rejects with an AbortError.
 */
export async function stream(path, body, onEvent, signal) {
  const res = await request(path, { method: 'POST', body, raw: true, signal });
  const reader = res.body.getReader();
  const stop = () => reader.cancel().catch(() => {});
  if (signal?.aborted) stop(); else signal?.addEventListener('abort', stop, { once: true });
  const parser = createSseParser();
  let last = null;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      if (done) break;
      for (const event of parser(value)) {
        if (event.type === 'error') throw new ApiError(event.message, 500);
        onEvent(event);
        last = event;
      }
    }
  } catch (err) {
    if (err instanceof ApiError || err.name === 'AbortError') throw err;
    throw new ApiError('The connection was lost while the answer was being written. Please try again.', 0);
  } finally {
    signal?.removeEventListener('abort', stop);
  }
  if (last?.type !== 'done') throw new ApiError('The answer stopped before it was finished. Please try again.', 0);
  return last;
}

/** Upload with progress events (fetch has no upload progress). */
export function upload(path, formData, onProgress, method = 'POST') {
  const ready = tokenStore.get() && tokenStore.expiring(120) ? refreshSession() : Promise.resolve(); // a long upload must start with a fresh token
  return ready.then(() => new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, `${API_BASE}${path}`);
    const token = tokenStore.get();
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      invalidateCache();
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new ApiError(data?.detail || `Upload failed (${xhr.status})`, xhr.status, data));
    };
    xhr.onerror = () => reject(new ApiError('Upload failed — the server is unreachable.', 0));
    xhr.send(formData);
  }));
}

/** A protected binary (cover art) as a Blob — <img> tags cannot send the auth header themselves. */
export async function fetchBlob(path) {
  const res = await request(path, { raw: true });
  return res.blob();
}

/** Download a protected file and hand it to the browser as a save. */
export async function download(path, { method = 'GET', body, filename } = {}) {
  const res = await request(path, { method, body, raw: true });
  const blob = await res.blob();
  const disposition = res.headers.get('content-disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const name = filename || (match ? match[1] : 'download');
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** URL for media elements that cannot send headers. Uses a read-only media token, never the access token. */
export const mediaUrl = (path) => `${API_BASE}${path}${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(tokenStore.getMedia() || '')}`;

// ─── Endpoints ────────────────────────────────────────────────────────────────
// Reads are de-duplicated while in flight and kept for a few seconds, so two components asking for the same list
// (or a quick back-and-forth between pages) cost one round trip. Any write clears the cache.
const READ_TTL = 15000;
const NO_CACHE = /^\/(jobs|health|auth|tts|ai|agent|library)(\/|$|\?)/;
const reads = new Map(); // key -> { at, promise }
export const invalidateCache = () => reads.clear();

const clone = (d) => (d && typeof d === 'object' ? structuredClone(d) : d);
const keyOf = (p, query) => p + JSON.stringify(query || {});

// ─── Cache peeks (stale-while-revalidate) ─────────────────────────────────────
// useQuery calls its loader once in "peek" mode while rendering: every read answers synchronously from the persistent
// cache instead of the network, so a page draws its last known data on the very first frame and then refreshes.
let peeking = false;
class Peek {
  constructor(hit, data) { this.hit = hit; this.data = data; }
  then() { return new Peek(false); } // awaiting a peek never resumes: an async loader simply yields no peek
  catch() { return this; }
  finally() { return this; }
}
/** Run `fn` against the cache only. Returns { data } when it could be answered from what is stored, else null. */
export function peekQuery(fn) {
  if (!swr.ready.done) return null;
  const realFetch = window.fetch;
  peeking = true;
  window.fetch = () => new Promise(() => {}); // loaders that call fetch() themselves must not fire during render
  try {
    const r = fn();
    return r instanceof Peek && r.hit ? { data: r.data } : null;
  } catch { return null; } finally {
    peeking = false;
    window.fetch = realFetch;
  }
}
/** The last stored answer for a read (any age), or undefined. */
export const cachedRead = (p, query) => swr.peek(keyOf(p, query));

const get = (p, query, opts) => {
  if (opts?.signal || opts?.raw || NO_CACHE.test(p)) return request(p, { query, ...opts });
  const key = keyOf(p, query);
  if (peeking) { const d = swr.peek(key); return new Peek(d !== undefined, d); }
  const hit = reads.get(key);
  if (hit && Date.now() - hit.at < READ_TTL) return hit.promise.then(clone);
  const promise = request(p, { query, ...opts });
  reads.set(key, { at: Date.now(), promise });
  promise.then((d) => swr.put(key, d), () => reads.delete(key));
  return promise.then(clone);
};
/** Cache-first read for content that rarely changes (chapter text): answer from the device at once, refresh quietly. */
const getCached = (p, query) => {
  if (peeking) return get(p, query);
  const stored = swr.peek(keyOf(p, query));
  if (stored === undefined) return get(p, query);
  get(p, query).catch(() => {});
  return Promise.resolve(stored);
};
const write = (method) => (p, body, opts) => { if (peeking) return new Peek(false); invalidateCache(); return request(p, { method, body, ...opts }); };

/** Same request within the same 15 s window => same key, so a double-click or a retry never starts a second generation job. */
const idempotencyKey = (scope, body) => {
  let h = 5381;
  const text = `${scope}|${JSON.stringify(body)}|${Math.floor(Date.now() / 15000)}`;
  for (let i = 0; i < text.length; i += 1) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return `rv-${h.toString(36)}-${text.length}`;
};
const postOnce = (scope) => (p, body) => post(p, body, { headers: { 'Idempotency-Key': idempotencyKey(scope + p, body) } });
const post = write('POST');
const put = write('PUT');
const patch = write('PATCH');
const del = (p) => { if (peeking) return new Peek(false); invalidateCache(); return request(p, { method: 'DELETE' }); };

// ─── Changes that also work offline ───────────────────────────────────────────
const syncListeners = new Set();
/** `fn({sent, refused})` after waiting changes reached the server. */
export const onSynced = (fn) => { syncListeners.add(fn); return () => syncListeners.delete(fn); };
export const outbox = createOutbox({
  storage: browserStorage(),
  account: () => swr.scopeOf(tokenStore.get()),
  send: (op) => {
    invalidateCache();
    // a change that waited says how long ago it was made (not when: this device's clock may be wrong), so the newest edit wins
    const body = op.n && op.body ? { ...op.body, age: Math.max(0, (Date.now() - Date.parse(op.at)) / 1000) } : op.body;
    return request(op.path, { method: op.method, body });
  },
  onSynced: (result) => { invalidateCache(); syncListeners.forEach((fn) => fn(result)); },
});
const change = (op) => (peeking ? new Peek(false) : outbox.write(op));
const createItem = (kind, path, data, item, doc) => {
  const id = newId();
  return change({ kind, action: 'create', id, doc, method: 'POST', path, body: { ...data, id }, item: { created_at: new Date().toISOString(), ...item, id } });
};
const updateItem = (kind, path, id, data) => change({ kind, action: 'update', id, method: 'PATCH', path, body: data, patch: data, item: { ...data, id } });
const removeItem = (kind, path, id) => change({ kind, action: 'remove', id, method: 'DELETE', path, item: null });

/** A read that shows this device's waiting changes, and answers from the last stored copy when the server is out of reach. */
const readWithChanges = (path, fix, query) => {
  const r = get(path, query);
  if (r instanceof Peek) return r.hit ? new Peek(true, fix(r.data)) : r;
  return r.catch((err) => {
    const stored = unreachable(err) ? swr.peek(keyOf(path, query)) : undefined;
    if (stored === undefined) throw err;
    return stored;
  }).then(async (data) => { await outbox.ready; return fix(data); });
};
const atWaitingPlace = (id) => (doc) => {
  const p = doc && outbox.place(id);
  return p ? { ...doc, current_chapter: p.chapter_index, scroll_ratio: p.scroll_ratio, last_mode: p.mode || doc.last_mode } : doc;
};
/** The stored copy of a document, at the place this device last read. */
export const cachedDocument = (id) => atWaitingPlace(id)(cachedRead(`/documents/${id}`));

/** Items made on this device do not know their book's title yet. */
const withTitles = (list) => list.map((x) => (x.document_id && !x.document_title ? { ...x, document_title: cachedRead(`/documents/${x.document_id}`)?.title } : x));

export const api = {
  health: () => get('/health'),

  auth: {
    login: (email, password) => post('/auth/login', { email, password }),
    verifyMfa: (mfa_token, code) => post('/auth/2fa/verify', { mfa_token, code }),
    security: () => get('/auth/security'),
    mfaSetup: () => post('/auth/2fa/setup'),
    mfaEnable: (code) => post('/auth/2fa/enable', { code }),
    mfaDisable: (code, password) => post('/auth/2fa/disable', { code, password }),
    register: (name, email, password) => post('/auth/register', { name, email, password }),
    demo: () => post('/auth/demo'),
    config: () => get('/auth/config'),
    forgotPassword: (email) => post('/auth/password/forgot', { email }),
    // links work once, so these are never sent twice: a repeat after a lost answer would wrongly say "already used"
    resetPassword: (token, new_password) => request('/auth/password/reset', { method: 'POST', body: { token, new_password }, retry: false }),
    verifyEmail: (token) => request('/auth/email/verify', { method: 'POST', body: { token }, retry: false }),
    resendVerification: () => post('/auth/email/resend'),
    google: (credential) => post('/auth/google', { credential }),
    me: () => get('/auth/me'),
    update: (data) => patch('/auth/me', data),
    preferences: (preferences) => put('/auth/me/preferences', { preferences }),
    changePassword: (current_password, new_password) => post('/auth/me/password', { current_password, new_password }),
    exportData: () => download('/auth/me/export'),
    // Deleting needs the password again (or the typed email for Google-only accounts), plus a two-step code when that is on.
    deleteAccount: (proof) => post('/auth/me/delete', proof),
    logout: () => { const r = tokenStore.getRefresh(); return r ? request('/auth/logout', { method: 'POST', body: { refresh_token: r }, retry: false }).catch(() => {}) : Promise.resolve(); },
    sessions: () => get('/auth/sessions'),
    revokeSession: (id) => del(`/auth/sessions/${encodeURIComponent(id)}`),
    revokeOtherSessions: () => post('/auth/sessions/revoke-others'),
  },

  catalog: {
    gutenberg: (query) => get('/catalog/gutenberg', query),
    fresh: () => get('/catalog/new'),
  },

  documents: {
    list: (query) => get('/documents', query),
    tags: () => get('/documents/tags'),
    recommendations: () => get('/documents/recommendations'),
    get: (id) => { const r = get(`/documents/${id}`); return r instanceof Peek ? r : r.then(async (d) => { await outbox.ready; return atWaitingPlace(id)(d); }); },
    upload: (file, onProgress) => {
      const fd = new FormData();
      fd.append('file', file);
      return upload('/documents/upload', fd, onProgress);
    },
    createText: (data) => post('/documents/text', data),
    importCatalog: (data) => post('/catalog/import', data),
    update: (id, data) => patch(`/documents/${id}`, data),
    remove: (id) => { if (!peeking) swr.drop(`/documents/${id}`); return del(`/documents/${id}`); },
    open: (id) => post(`/documents/${id}/open`),
    chapter: (id, index) => getCached(`/documents/${id}/chapters/${index}`),
    assetUrl: (id, assetId) => mediaUrl(`/documents/${id}/assets/${assetId}`),
    package: (id) => get(`/documents/${id}/package`),
    downloadFile: (id) => download(`/documents/${id}/file`),
    render: (id) => get(`/documents/${id}/render`),
    exportHighlights: (id, format) => download(`/documents/${id}/highlights/export?format=${format}`),
    report: (id, data) => post(`/documents/${id}/reports`, data),
    outline: (id) => get(`/documents/${id}/outline`),
    setCover: (id, file) => { const fd = new FormData(); fd.append('file', file, file.name || 'cover'); return upload(`/documents/${id}/cover`, fd, undefined, 'PUT'); },
    removeCover: (id) => del(`/documents/${id}/cover`),
    progress: (id, data) => change({ kind: 'progress', action: 'update', doc: id, method: 'PUT', path: `/documents/${id}/progress`, body: data, item: {} }),
    search: (id, q) => get(`/documents/${id}/search`, { q }),
    highlights: (id) => readWithChanges(`/documents/${id}/highlights`, (l) => outbox.apply('highlight', l, id)),
    addHighlight: (id, data) => createItem('highlight', `/documents/${id}/highlights`, data, { note: null, marks: {}, pinned: false, ...data, document_id: id }, id),
    updateHighlight: (hid, data) => updateItem('highlight', `/documents/highlights/${hid}`, hid, data),
    removeHighlight: (hid) => removeItem('highlight', `/documents/highlights/${hid}`, hid),
    sketches: (id, chapter) => get(`/documents/${id}/sketches`, { chapter }),
    addSketch: (id, data) => post(`/documents/${id}/sketches`, data),
    removeSketch: (sid) => del(`/documents/sketches/${sid}`),
    clearSketches: (id, chapter) => del(`/documents/${id}/sketches?chapter=${chapter}`),
    bookmarks: (id) => readWithChanges(`/documents/${id}/bookmarks`, (l) => outbox.apply('bookmark', l, id)),
    addBookmark: (id, data) => createItem('bookmark', `/documents/${id}/bookmarks`, data, { ...data, document_id: id }, id),
    removeBookmark: (bid) => removeItem('bookmark', `/documents/bookmarks/${bid}`, bid),
  },

  notes: {
    list: (query) => get('/notes', query),
    notebook: () => readWithChanges('/notes/notebook', (d) => ({ ...d, notes: withTitles(outbox.apply('note', d.notes)), highlights: withTitles(outbox.apply('highlight', d.highlights)) })),
    create: (data) => createItem('note', '/notes', data, { content: '', quote: null, category: 'Note', pinned: false, document_id: null, ...data, type: data.note_type || 'note' }, data.document_id || undefined),
    update: (id, data) => updateItem('note', `/notes/${id}`, id, data),
    remove: (id) => removeItem('note', `/notes/${id}`, id),
    exportMarkdown: () => download('/notes/export/markdown'),
  },

  ai: {
    overview: (data) => post('/ai/overview', data),
    translate: (texts, target, source = 'en') => post('/ai/translate', { texts, target, source }),
    status: () => get('/ai/status'),
    test: () => post('/ai/test', {}),
    summarize: (document_id, chapter_index, depth) => post('/ai/summarize', { document_id, chapter_index, depth }),
    explain: (text, mode, document_id) => post('/ai/explain', { text, mode, document_id }),
    define: (term, document_id) => post('/ai/define', { term, document_id }),
    chat: (data) => post('/ai/chat', data),
    mindmap: (document_id, chapter_index) => post('/ai/mindmap', { document_id, chapter_index }),
    diagram: (data) => post('/ai/diagram', data),
    lesson: (document_id, chapter_index) => post('/ai/lesson', { document_id, chapter_index }),
    quiz: (document_id, chapter_index, count = 6) => post('/ai/quiz', { document_id, chapter_index, count }),
    grade: (answer, reference) => post('/ai/quiz/grade', { answer, reference }),
    compare: (data) => post('/ai/compare', data),
    visual: (query) => post('/ai/visual', { query }),
    recommendations: () => get('/ai/recommendations'),
  },

  tts: {
    status: () => get('/tts/status'),
    voices: () => get('/tts/voices'),
    synthesize: (text, voice, raw) => { const delivery = withStyle(raw); return post('/tts/synthesize', { text, voice, emotion: delivery?.emotion, pitch_shift: delivery?.shift || 0, pace: delivery?.pace, energy: delivery?.energy, articulation: delivery?.articulation, language: delivery?.language, glossary: delivery?.glossary, natural: delivery?.natural, position: delivery?.position, human: delivery?.human !== false }); },
    languages: () => get('/tts/languages'),
    cast: (docId, names) => post(`/documents/${docId}/cast`, { names }),
  },

  decks: {
    list: () => get('/decks'),
    get: (id) => get(`/decks/${id}`),
    ask: (id, data) => post(`/decks/${id}/ask`, data),
    /** From a library document. */
    create: (data) => postOnce('deck')('/decks', data),
    /** From any readable file (TXT, MD, DOCX, PDF, XML, HTML, EPUB, PPTX…), without adding it to the library. */
    upload: (file, opts, onProgress) => {
      const fd = new FormData();
      fd.append('file', file);
      Object.entries(opts).forEach(([k, v]) => fd.append(k, String(v)));
      return upload('/decks/upload', fd, onProgress);
    },
    update: (id, data) => patch(`/decks/${id}`, data),
    remove: (id) => del(`/decks/${id}`),
    exportPptx: (id) => download(`/decks/${id}/export.pptx`),
  },

  audio: {
    tones: () => get('/audio/tones'),
    preview: (tone, text) => post('/audio/preview', { tone, text }),
    list: () => get('/audio/audiobooks'),
    create: (data) => postOnce('audio')('/audio/audiobooks', data),
    get: (id) => get(`/audio/audiobooks/${id}`),
    update: (id, data) => patch(`/audio/audiobooks/${id}`, data),
    remove: (id) => del(`/audio/audiobooks/${id}`),
    regenerate: (id) => post(`/audio/audiobooks/${id}/regenerate`),
    downloadScript: (id) => download(`/audio/audiobooks/${id}/script.txt`),
    collab: {
      list: () => get('/audio/collab'),
      create: (data) => post('/audio/collab', data),
      update: (id, data) => patch(`/audio/collab/${id}`, data),
      remove: (id) => del(`/audio/collab/${id}`),
      upload: (id, assignmentId, blob, seconds, onProgress) => {
        const fd = new FormData();
        fd.append('assignment_id', assignmentId);
        fd.append('duration_seconds', String(seconds || 0));
        fd.append('file', blob, `take.${blob.type.includes('ogg') ? 'ogg' : blob.type.includes('mp4') ? 'm4a' : 'webm'}`);
        return upload(`/audio/collab/${id}/recordings`, fd, onProgress);
      },
      recordingUrl: (id, rid) => mediaUrl(`/audio/collab/${id}/recordings/${rid}`),
      fetchRecording: (id, rid) => request(`/audio/collab/${id}/recordings/${rid}`, { raw: true }).then((r) => r.arrayBuffer()),
      removeRecording: (id, rid) => del(`/audio/collab/${id}/recordings/${rid}`),
    },
  },

  research: {
    list: () => get('/research'),
    create: (data) => post('/research', data),
    get: (id) => get(`/research/${id}`),
    update: (id, data) => patch(`/research/${id}`, data),
    remove: (id) => del(`/research/${id}`),
    discover: (id, query, limit = 15) => post(`/research/${id}/discover`, { query, limit }),
    addReferences: (id, items) => post(`/research/${id}/references`, items),
    updateReference: (id, rid, data) => patch(`/research/${id}/references/${rid}`, data),
    removeReference: (id, rid) => del(`/research/${id}/references/${rid}`),
    citations: (id, style) => get(`/research/${id}/citations`, { style }),
    outline: (id) => post(`/research/${id}/outline`),
    draft: (id, key, action) => post(`/research/${id}/sections/${key}`, { action }),
    editSection: (id, key, content) => put(`/research/${id}/sections/${key}`, { content }),
    restore: (id, key, version) => post(`/research/${id}/sections/${key}/restore/${version}`),
    review: (id) => get(`/research/${id}/review`),
    export: (id, format) => download(`/research/${id}/export`, { method: 'POST', body: { format } }),
    // Research Lab
    webSearch: (id, query, limit = 8) => post(`/research/${id}/web/search`, { query, limit }),
    webIngest: (id, data) => post(`/research/${id}/web/ingest`, data),
    webPages: (id) => get(`/research/${id}/web/pages`),
    webPage: (id, pid) => get(`/research/${id}/web/pages/${pid}`),
    webRemove: (id, pid) => del(`/research/${id}/web/pages/${pid}`),
    webPromote: (id, pid) => post(`/research/${id}/web/pages/${pid}/promote`),
    addByDoi: (id, doi) => post(`/research/${id}/references/doi`, { doi }),
    ideas: (id, focus = '') => post(`/research/${id}/ideas`, { focus }),
    insights: (id) => get(`/research/${id}/insights`),
    integrityCheck: (id, opts) => post(`/research/${id}/integrity/check`, opts),
    integrityRewrite: (id, sentence, match) => post(`/research/${id}/integrity/rewrite`, { sentence, match }),
    voiceAnalyze: (id, data) => post(`/research/${id}/voice/analyze`, data),
    voicePolish: (id, data) => post(`/research/${id}/voice/polish`, data),
    setWorkspace: (id, data) => put(`/research/${id}/workspace`, data),
    readiness: (id) => get(`/research/${id}/readiness`),
    reviewers: (id) => post(`/research/${id}/reviewers`),
    coverLetter: (id, data) => post(`/research/${id}/cover-letter`, data),
    disclosure: (id) => get(`/research/${id}/disclosure`),
  },

  transcribe: {
    status: () => get('/transcribe/status'),
    /** A recording → a background job whose result is the transcript (and, with `save`, a library document). */
    start: (file, opts, onProgress) => {
      const fd = new FormData();
      fd.append('file', file);
      Object.entries(opts).forEach(([k, v]) => v !== '' && v != null && fd.append(k, String(v)));
      return upload('/transcribe', fd, onProgress);
    },
    /** A short voice clip → text straight away. */
    dictate: (blob, ext = 'webm') => {
      const fd = new FormData();
      fd.append('file', blob, `clip.${ext}`);
      return upload('/transcribe/dictate', fd);
    },
  },

  library: {
    search: (q, query) => get('/library/search', { q, ...query }),
    /** One question to every book (or `document_ids`): events `sources`, `delta`, `reset`, then `done`. */
    ask: (data, onEvent, signal) => stream('/library/ask', data, onEvent, signal),
  },

  agent: {
    status: () => get('/agent/status'),
    chat: (data) => request('/agent/chat', { method: 'POST', body: { tz_offset: new Date().getTimezoneOffset(), ...data } }),
    /** The same reply written live: events `delta`, `reset`, `status`, then `done` with everything `chat` returns. */
    chatLive: (data, onEvent, signal) => stream('/agent/chat/stream', { tz_offset: new Date().getTimezoneOffset(), ...data }, onEvent, signal),
    briefing: () => get('/agent/briefing', { tz_offset: new Date().getTimezoneOffset() }),
    profile: () => get('/agent/profile', { tz_offset: new Date().getTimezoneOffset() }),
    checkin: (mood) => request('/agent/checkin', { method: 'POST', body: { mood, tz_offset: new Date().getTimezoneOffset() } }),
    /** Fire-and-forget signal (quiz result, answer feedback); never blocks or surfaces an error. */
    event: (kind, payload, document_id) => request('/agent/events', { method: 'POST', body: { kind, payload, document_id } }).catch(() => {}),
    settings: (data) => request('/agent/settings', { method: 'PUT', body: data }),
    forget: (id) => request(`/agent/memories/${id}`, { method: 'DELETE' }),
    forgetAll: () => request('/agent/memories', { method: 'DELETE' }),
  },

  goals: {
    progress: (tz_offset) => get('/goals/progress', { tz_offset }),
    get: () => get('/goals'),
    set: (data) => put('/goals', data),
  },
  collections: {
    list: () => get('/collections'),
    create: (data) => post('/collections', data),
    update: (id, data) => patch(`/collections/${id}`, data),
    remove: (id) => del(`/collections/${id}`),
    add: (id, document_id) => post(`/collections/${id}/documents`, { document_id }),
    removeDoc: (id, documentId) => del(`/collections/${id}/documents/${documentId}`),
  },
  shares: {
    list: () => get('/shares'),
    create: (data) => post('/shares', data),
    revoke: (id) => del(`/shares/${id}`),
    view: (token) => get(`/shared/${encodeURIComponent(token)}`),
  },
  study: {
    exportCards: (format) => download(`/study/export?format=${format}`),
    queue: (params) => get('/study/queue', params),
    stats: () => get('/study/stats'),
    review: (id, grade) => post(`/study/cards/${id}/review`, { grade }),
    create: (data) => post('/study/cards', data),
    fromHighlights: (document_id) => post('/study/from-highlights', { document_id, count: 40 }),
    fromDocument: (document_id, count = 10) => post('/study/from-document', { document_id, count }),
    suspend: (id) => patch(`/study/cards/${id}`, { suspended: true }),
    remove: (id) => del(`/study/cards/${id}`),
    coach: { // `today` is the reader's local date (lib/dates.js)
      get: (today) => get('/study/coach', { today }),
      save: (today, plan) => put(`/study/coach/plan?today=${today}`, plan),
      remove: () => del('/study/coach/plan'),
      tick: (today, id, done) => patch(`/study/coach/tasks/${id}?today=${today}`, { done }),
      practice: (body) => post('/study/coach/practice', body),
    },
  },
  quizzes: {
    list: () => get('/quizzes'),
    get: (id) => get(`/quizzes/${id}`),
    create: (data) => post('/quizzes', data),
    generate: (data) => post('/quizzes/generate', data),
    update: (id, data) => patch(`/quizzes/${id}`, data),
    aiEdit: (id, prompt) => post(`/quizzes/${id}/ai-edit`, { prompt }),
    attempt: (id, score, total, answers = []) => post(`/quizzes/${id}/attempts`, { score, total, answers }),
    remove: (id) => del(`/quizzes/${id}`),
  },
  playback: {
    state: () => get('/playback/state'),
    saveState: (body) => put('/playback/state', body),
  },
  lookup: (term, lang = 'en', context = '') => get('/lookup', { term, lang, ...(context ? { context } : {}) }),
  research_verify: (data) => post('/research/verify', data),
  research_graph: (data) => post('/research/graph', data),
  sources: {
    artifacts: (documentId) => get(`/sources/${documentId}/artifacts`),
  },
  activity: {
    logSession: (data) => post('/sessions', data),
    stats: () => get('/stats', { tz_offset: new Date().getTimezoneOffset() }),
    search: (q, signal) => get('/search', { q }, { signal }),
    jobs: (active) => get('/jobs', { active }),
    cancelJob: (id) => post(`/jobs/${id}/cancel`),
    retryJob: (id) => post(`/jobs/${id}/retry`),
    job: (id) => get(`/jobs/${id}`),
    markSeen: () => post('/jobs/mark-seen'),
    clearJobs: () => del('/jobs'),
  },
};
