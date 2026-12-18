import { useCallback, useEffect, useRef, useState } from 'react';
import { peekQuery } from '../api/client';

/**
 * Minimal data-fetching hook: runs `fn` when deps change, exposes loading/error,
 * a `reload()` that keeps stale data visible, and `setData` for optimistic updates.
 */
export function useQuery(fn, deps = [], { enabled = true, initial = null } = {}) {
  // the first frame shows the last known answer from the device cache (if any); the network refreshes it right after
  const first = useRef(undefined);
  if (first.current === undefined) first.current = (enabled && peekQuery(fn)) || null;
  const [data, setData] = useState(() => (first.current ? first.current.data : initial));
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(enabled && !first.current);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const seq = useRef(0);
  const hasData = useRef(first.current != null || initial != null);
  const mounted = useRef(false);

  const run = useCallback(async () => {
    const id = ++seq.current;
    setLoading((l) => l || !hasData.current); // a background reload keeps the page steady instead of flashing a loader
    setError(null);
    try {
      const result = await fnRef.current();
      if (id === seq.current) {
        hasData.current = true;
        // identical data → keep the old reference so nothing downstream re-renders
        setData((prev) => (prev != null && JSON.stringify(prev) === JSON.stringify(result) ? prev : result));
      }
      return result;
    } catch (err) {
      if (id === seq.current && err?.name !== 'AbortError') setError(err);
      return undefined;
    } finally {
      if (id === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true; // the first load may already be showing a cached copy
    } else {
      // new inputs: show their cached copy straight away if there is one, otherwise this is a real load
      const p = enabled ? peekQuery(fnRef.current) : null;
      hasData.current = !!p;
      if (p) setData(p.data);
    }
    if (enabled) run();
    else setLoading(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, ...deps]);

  return { data, error, loading, reload: run, setData };
}

/** Wraps an async action with pending state and error capture. */
export function useAction(fn) {
  const [pending, setPending] = useState(false);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const run = useCallback(async (...args) => {
    setPending(true);
    try {
      return await fnRef.current(...args);
    } finally {
      setPending(false);
    }
  }, []);
  return [run, pending];
}

export function useDebounce(value, delay = 250) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), delay);
    return () => clearTimeout(t);
  }, [value, delay]);
  return v;
}

export function useInterval(fn, delay) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    if (delay == null) return undefined;
    const t = setInterval(() => ref.current(), delay);
    return () => clearInterval(t);
  }, [delay]);
}

export function useClickOutside(ref, handler, active = true) {
  useEffect(() => {
    if (!active) return undefined;
    const listener = (e) => {
      if (ref.current && !ref.current.contains(e.target)) handler(e);
    };
    document.addEventListener('pointerdown', listener);
    return () => document.removeEventListener('pointerdown', listener);
  }, [ref, handler, active]);
}

export function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setMatches(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, [query]);
  return matches;
}
