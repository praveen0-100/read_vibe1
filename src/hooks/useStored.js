import { useCallback, useState } from 'react';

/** A setting remembered on this device (localStorage), for choices that belong to the screen rather than to the account. */
export function useStored(key, initial) {
  const [value, setValue] = useState(() => {
    try { const raw = localStorage.getItem(key); return raw == null ? initial : JSON.parse(raw); } catch { return initial; }
  });
  const set = useCallback((next) => {
    setValue(next);
    try { localStorage.setItem(key, JSON.stringify(next)); } catch { /* private mode: it lasts until the page closes */ }
  }, [key]);
  return [value, set];
}
