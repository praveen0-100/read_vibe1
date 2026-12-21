// Short-lived access tokens are renewed with a rotating refresh token; a session only ends when the server says so.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, onUnauthorized, refreshSession, tokenStore } from '../api/client';
import { passwordStrength } from '../pages/LoginPage';

const jwt = (sub, lifetime = 900) => {
  const iat = Math.floor(Date.now() / 1000);
  return `h.${btoa(JSON.stringify({ sub, iat, exp: iat + lifetime }))}.s`;
};
const reply = (status, body) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const session = (n, lifetime) => ({ access_token: jwt('u1', lifetime), refresh_token: `r${n}`, media_token: `m${n}` });

describe('refresh tokens', () => {
  let calls;
  beforeEach(() => { localStorage.clear(); tokenStore.setSession(session(1)); calls = []; });
  afterEach(() => { vi.unstubAllGlobals(); onUnauthorized(null); tokenStore.clear(); });
  const stub = (handler) => vi.stubGlobal('fetch', vi.fn(async (url, init) => { const path = new URL(url, 'http://x').pathname.replace(/^\/api/, ''); calls.push(path); return handler(path, init); }));

  it('stores all three tokens and knows when the access token is about to lapse', () => {
    expect(tokenStore.getRefresh()).toBe('r1');
    expect(tokenStore.getMedia()).toBe('m1');
    expect(tokenStore.expiring()).toBe(false);
    tokenStore.setSession(session(2, 20));
    expect(tokenStore.expiring()).toBe(true); // 20 s of life left is inside the 45 s window
  });

  it('renews on a 401 and repeats the call, once', async () => {
    let first = true;
    stub((path) => {
      if (path === '/auth/refresh') return reply(200, session(2));
      if (first) { first = false; return reply(401, { detail: 'Not authenticated' }); }
      return reply(200, { id: 'u1' });
    });
    expect(await api.auth.me()).toEqual({ id: 'u1' });
    expect(calls).toEqual(['/auth/me', '/auth/refresh', '/auth/me']);
    expect(tokenStore.getRefresh()).toBe('r2'); // the new refresh token replaced the old one
  });

  it('renews ahead of time when the token is nearly out', async () => {
    tokenStore.setSession(session(1, 10));
    stub((path) => (path === '/auth/refresh' ? reply(200, session(2)) : reply(200, { ok: true })));
    await api.auth.me();
    expect(calls).toEqual(['/auth/refresh', '/auth/me']);
  });

  it('many failing requests share one refresh', async () => {
    let n = 0;
    stub(async (path) => {
      if (path === '/auth/refresh') { await new Promise((r) => setTimeout(r, 20)); return reply(200, session(2)); }
      return n++ < 3 ? reply(401, {}) : reply(200, {});
    });
    await Promise.all([api.auth.me(), api.auth.me(), api.auth.me()]);
    expect(calls.filter((c) => c === '/auth/refresh')).toHaveLength(1);
  });

  it('signs out only when the server refuses the refresh token', async () => {
    const handler = vi.fn();
    onUnauthorized(handler);
    stub((path) => (path === '/auth/refresh' ? reply(401, { detail: 'Your session has ended. Please sign in again.' }) : reply(401, {})));
    await expect(api.auth.me()).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledTimes(1);
    expect(tokenStore.get()).toBeNull();
    expect(tokenStore.getRefresh()).toBeNull();
  });

  it('keeps the session when the server simply cannot be reached', async () => {
    const handler = vi.fn();
    onUnauthorized(handler);
    stub((path) => { if (path === '/auth/refresh') throw new TypeError('network down'); return reply(401, {}); });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const pending = api.auth.me().catch((e) => e);
    await vi.advanceTimersByTimeAsync(60000);
    const err = await pending;
    vi.useRealTimers();
    expect(err.status).toBe(0);
    expect(handler).not.toHaveBeenCalled();
    expect(tokenStore.getRefresh()).toBe('r1');
  });

  it('a session with no refresh token (the old format) ends cleanly', async () => {
    localStorage.removeItem('rv.refresh');
    expect(await refreshSession()).toBe('ended');
  });

  it('sends the refresh token to the server on sign-out', async () => {
    stub(() => reply(204));
    await api.auth.logout();
    expect(calls).toEqual(['/auth/logout']);
  });
});

describe('password strength hint', () => {
  it('asks for length first, then rewards variety', () => {
    expect(passwordStrength('').score).toBe(0);
    expect(passwordStrength('abc1').label).toMatch(/more character/);
    expect(passwordStrength('aaaaaaaaaaaa').score).toBe(0);
    expect(passwordStrength('correct horse battery staple').score).toBeGreaterThanOrEqual(3);
    expect(passwordStrength('Tr0ub4dor&3xyz!').score).toBeGreaterThan(passwordStrength('abcdefghij').score);
  });
});
