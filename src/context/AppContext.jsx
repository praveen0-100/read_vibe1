// ─── ReadVibe application state ──────────────────────────────────────────────
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api, invalidateCache, onSynced, onUnauthorized, outbox, tokenStore } from '../api/client';
import { loadLocalPrefs, mergePrefs, resolveTheme, saveLocalPrefs, upgradePrefs } from '../lib/prefs';
import { resolveMood } from '../lib/mood';
import { resolveSkin } from '../lib/skins';
import { setNarrationStyle } from '../lib/narrationStyle';
import { configureSpeech } from '../lib/sayAloud';

const AppCtx = createContext(null);
const USER_KEY = 'rv.user';
// The last signed-in profile is kept so a returning reader sees the app at once instead of a spinner while a sleeping server wakes.
const cachedUser = () => { try { return tokenStore.get() ? JSON.parse(localStorage.getItem(USER_KEY)) : null; } catch { return null; } };
const DEMO_KEY = 'rv.demo';
const isDemoSession = () => { try { return localStorage.getItem(DEMO_KEY) === '1'; } catch { return false; } };
const markDemo = (on) => { try { on ? localStorage.setItem(DEMO_KEY, '1') : localStorage.removeItem(DEMO_KEY); } catch { /* storage unavailable */ } };
const cacheUser = (u) => { try { u ? localStorage.setItem(USER_KEY, JSON.stringify(u)) : localStorage.removeItem(USER_KEY); } catch { /* storage unavailable */ } };
let toastSeq = 0;

export function AppProvider({ children }) {
  // ─── Auth ──────────────────────────────────────────────────────────────────
  const [user, setUser] = useState(cachedUser);
  const [authStatus, setAuthStatus] = useState(() => (!tokenStore.get() ? 'anon' : cachedUser() ? 'authed' : 'loading'));

  // ─── Preferences ───────────────────────────────────────────────────────────
  const [prefs, setPrefsState] = useState(loadLocalPrefs);
  const syncTimer = useRef(null);

  const setPrefs = useCallback((patch) => {
    setPrefsState((prev) => {
      const next = mergePrefs(prev, typeof patch === 'function' ? patch(prev) : patch);
      saveLocalPrefs(next);
      clearTimeout(syncTimer.current);
      syncTimer.current = setTimeout(() => {
        if (tokenStore.get()) api.auth.preferences(next).catch(() => { /* retried on next change */ });
      }, 800);
      return next;
    });
  }, []);

  // ─── Toasts ────────────────────────────────────────────────────────────────
  const [toasts, setToasts] = useState([]);
  const dismissToast = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const notify = useCallback((msg, type = 'success', { action, duration } = {}) => {
    const id = ++toastSeq;
    setToasts((t) => [...t.slice(-3), { id, msg, type, action }]);
    setTimeout(() => dismissToast(id), duration ?? (action ? 6000 : type === 'error' ? 5000 : 3000));
    return id;
  }, [dismissToast]);
  const notifyError = useCallback((err, fallback = 'Something went wrong') => notify(err?.message || fallback, 'error'), [notify]);

  // ─── Confirm dialog ────────────────────────────────────────────────────────
  const [confirmState, setConfirmState] = useState(null);
  const confirm = useCallback((opts) => new Promise((resolve) => setConfirmState({ ...opts, resolve })), []);
  const closeConfirm = useCallback((value) => {
    setConfirmState((s) => { s?.resolve(value); return null; });
  }, []);

  // ─── Overlays ──────────────────────────────────────────────────────────────
  const [searchOpen, setSearchOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [ai, setAI] = useState({ open: false });
  const openAI = useCallback((opts = {}) => setAI({ open: true, tab: 'tools', ...opts }), []);
  const closeAI = useCallback(() => setAI((s) => ({ ...s, open: false })), []);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => localStorage.getItem('rv.sidebar') === 'collapsed');
  const toggleSidebar = useCallback(() => setSidebarCollapsed((c) => {
    try { localStorage.setItem('rv.sidebar', c ? 'expanded' : 'collapsed'); } catch { /* ignore */ }
    return !c;
  }), []);

  // ─── Data version: bump to make pages refetch after background changes ─────
  const [dataVersion, setDataVersion] = useState(0);
  const refreshData = useCallback(() => { invalidateCache(); setDataVersion((v) => v + 1); }, []);

  // ─── Background jobs & notifications ───────────────────────────────────────
  const [jobs, setJobs] = useState([]);
  const watchers = useRef(new Map());
  const recovering = useRef(null);
  const [polling, setPolling] = useState(false);

  const loadJobs = useCallback(async () => {
    try {
      const list = await api.activity.jobs(false);
      // keep the old array when nothing changed, so the 1.5 s poll does not re-render every page
      setJobs((prev) => (JSON.stringify(prev) === JSON.stringify(list) ? prev : list));
      const active = list.filter((j) => j.status === 'queued' || j.status === 'processing');
      for (const [id, cb] of watchers.current) {
        const job = list.find((j) => j.id === id);
        if (job && (job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled')) {
          watchers.current.delete(id);
          cb?.(job);
          refreshData();
        }
      }
      setPolling(active.length > 0 || watchers.current.size > 0);
    } catch { /* offline: try later */ }
  }, [refreshData]);

  const trackJob = useCallback((jobId, onDone) => {
    watchers.current.set(jobId, onDone);
    setPolling(true);
    loadJobs();
  }, [loadJobs]);

  useEffect(() => {
    if (!polling || authStatus !== 'authed') return undefined;
    const t = setInterval(loadJobs, 1500);
    return () => clearInterval(t);
  }, [polling, loadJobs, authStatus]);

  // ─── Online status ─────────────────────────────────────────────────────────
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener('online', on);
    window.addEventListener('offline', off);
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off); };
  }, []);

  // changes made offline: sent when the connection is back, when the app opens, and every half minute while some are waiting
  const [waiting, setWaiting] = useState(0);
  useEffect(() => { setWaiting(outbox.count()); return outbox.subscribe(setWaiting); }, [user?.id]);
  useEffect(() => { if (online && authStatus === 'authed') outbox.flush(); }, [online, authStatus, user?.id]);
  useEffect(() => {
    if (!waiting || !online || authStatus !== 'authed') return undefined;
    const t = setInterval(() => outbox.flush(), 30000);
    return () => clearInterval(t);
  }, [waiting, online, authStatus]);
  useEffect(() => onSynced(({ sent, refused }) => {
    refreshData();
    if (sent) notify(`${sent} ${sent === 1 ? 'change' : 'changes'} made offline ${sent === 1 ? 'is' : 'are'} saved to your account`, 'success');
    if (refused.length) notify(`${refused.length} offline ${refused.length === 1 ? 'change' : 'changes'} could not be saved: the book or note was removed elsewhere`, 'warning');
  }), [refreshData, notify]);

  // ─── Session bootstrap ─────────────────────────────────────────────────────
  const finishLogin = useCallback((res) => {
    invalidateCache(); // never show the previous account's cached lists
    tokenStore.setSession(res);
    cacheUser(res.user);
    setUser(res.user);
    if (res.user?.preferences && Object.keys(res.user.preferences).length) {
      const merged = mergePrefs(upgradePrefs(res.user.preferences));
      setPrefsState(merged);
      saveLocalPrefs(merged);
    }
    setAuthStatus('authed');
    loadJobs();
    return res.user;
  }, [loadJobs]);

  const logout = useCallback(() => {
    markDemo(false);
    invalidateCache();
    api.auth.logout(); // ends this device's session on the server too (reads the refresh token before it is cleared)
    tokenStore.clear();
    cacheUser(null);
    window.google?.accounts?.id?.disableAutoSelect(); // don't silently re-sign-in with Google
    setUser(null);
    setJobs([]);
    setAI({ open: false });
    setAuthStatus('anon');
  }, []);

  useEffect(() => {
    onUnauthorized(() => {
      cacheUser(null);
      // The hosted API's database can be reset on a restart, which invalidates old tokens. A demo session has no
      // credentials to lose, so quietly open a fresh one instead of bouncing the visitor to the login page.
      if (isDemoSession()) {
        // One recovery at a time (several requests fail together), with retries in case the API is mid-restart.
        recovering.current ||= (async () => {
          for (let attempt = 0; attempt < 4; attempt++) {
            try {
              finishLogin(await api.auth.demo());
              refreshData(); // the page that was loading when the token failed asks again with the new session
              return;
            } catch { await new Promise((r) => setTimeout(r, 1500 * (attempt + 1))); }
          }
          setUser(null);
          setAuthStatus('anon');
        })().finally(() => { recovering.current = null; });
        return;
      }
      setUser(null);
      setAuthStatus('anon');
    });
    if (!tokenStore.get()) return;
    api.auth.me()
      .then((u) => {
        cacheUser(u);
        setUser(u);
        if (u.preferences && Object.keys(u.preferences).length) {
          const merged = mergePrefs(loadLocalPrefs(), upgradePrefs(u.preferences));
          setPrefsState(merged);
          saveLocalPrefs(merged);
        }
        setAuthStatus('authed');
        loadJobs();
      })
      .catch((err) => {
        // Keep the session when merely offline; drop it only when the token is rejected.
        if (err.status === 401) { if (!isDemoSession()) { cacheUser(null); setAuthStatus('anon'); } }
        else { setUser((u) => u || { name: 'Reader', email: '', offline: true }); setAuthStatus('authed'); }
      });
  }, [loadJobs, finishLogin, refreshData]);

  const auth = useMemo(() => ({
    // Returns the user, or { mfa: true, token } when the account has two-factor on (finish with completeMfa).
    login: async (email, password) => {
      markDemo(false);
      const res = await api.auth.login(email, password);
      return res.mfa_required ? { mfa: true, token: res.mfa_token } : finishLogin(res);
    },
    completeMfa: async (token, code) => finishLogin(await api.auth.verifyMfa(token, code)),
    register: async (name, email, password) => { markDemo(false); return finishLogin(await api.auth.register(name, email, password)); },
    demo: async () => { const res = await api.auth.demo(); markDemo(true); return finishLogin(res); },
    google: async (credential) => {
      markDemo(false);
      const res = await api.auth.google(credential);
      return res.mfa_required ? { mfa: true, token: res.mfa_token } : finishLogin(res); // two-step stays on for Google sign-ins too
    },
    logout,
  }), [finishLogin, logout]);

  // the narrator's tone and pitch apply to every voice request
  setNarrationStyle(prefs.audio);
  configureSpeech(prefs.audio);

  // ─── Apply theme & accessibility to <html> ─────────────────────────────────
  useEffect(() => {
    const root = document.documentElement;
    const apply = () => {
      root.dataset.theme = resolveTheme(prefs.theme);
      root.dataset.skin = resolveSkin(prefs.skin);
      root.dataset.accent = prefs.accent;
      root.dataset.mood = resolveMood(prefs.mood);
      root.dataset.motion = prefs.accessibility.reducedMotion ? 'reduced' : 'full';
      root.dataset.contrast = prefs.accessibility.highContrast ? 'high' : 'normal';
      root.dataset.targets = prefs.accessibility.largeTargets ? 'large' : 'normal';
      root.style.fontSize = `${(15 * prefs.accessibility.uiScale) / 100}px`;
      document.querySelector('meta[name="theme-color"]')?.setAttribute('content', getComputedStyle(root).getPropertyValue('--bg').trim() || (root.dataset.theme === 'light' ? '#f5f3ef' : '#11100e'));
    };
    apply();
    const hourly = prefs.mood === 'auto' ? setInterval(apply, 10 * 60 * 1000) : null; // "auto" moves on with the clock
    if (prefs.theme !== 'system') return () => clearInterval(hourly);
    const mq = window.matchMedia('(prefers-color-scheme: light)');
    mq.addEventListener('change', apply);
    return () => { clearInterval(hourly); mq.removeEventListener('change', apply); };
  }, [prefs.theme, prefs.skin, prefs.accent, prefs.mood, prefs.accessibility]);

  // one stable object between changes: consumers only re-render when something they read really changed
  const value = useMemo(() => ({
    user, setUser, authStatus, auth,
    prefs, setPrefs,
    toasts, notify, notifyError, dismissToast,
    confirm, confirmState, closeConfirm,
    searchOpen, setSearchOpen, uploadOpen, setUploadOpen,
    ai, openAI, closeAI,
    sidebarCollapsed, toggleSidebar,
    dataVersion, refreshData,
    jobs, loadJobs, trackJob,
    online, waiting,
  }), [ waiting, user, authStatus, auth, prefs, setPrefs, toasts, notify, notifyError, dismissToast, confirm, confirmState, closeConfirm, searchOpen, uploadOpen, ai, openAI, closeAI, sidebarCollapsed, toggleSidebar, dataVersion, refreshData, jobs, loadJobs, trackJob, online ]); // eslint-disable-line react-hooks/exhaustive-deps
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}

export const useApp = () => {
  const ctx = useContext(AppCtx);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
};
