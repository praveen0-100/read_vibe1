import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { DEFAULT_PREFS, mergePrefs, upgradePrefs } from '../lib/prefs';
import { DEFAULT_SKIN, resolveSkin } from '../lib/skins';

const html = readFileSync('index.html', 'utf8');
const bootScript = html.match(/<script>\s*\/\/ Apply the saved theme[\s\S]*?<\/script>/)[0].replace(/<\/?script>/g, '');

/** Run the pre-paint script from index.html against a saved value and return the style <html> ends up with. */
const bootSkin = (saved) => {
  const dataset = { theme: 'dark', skin: html.match(/<html[^>]*data-skin="(\w+)"/)[1] };
  const store = { getItem: () => (typeof saved === 'string' ? saved : saved && JSON.stringify(saved)) ?? null };
  new Function('localStorage', 'document', 'matchMedia', bootScript)(store, { documentElement: { dataset } }, () => ({ matches: false }));
  return dataset.skin;
};
const appSkin = (saved) => resolveSkin(mergePrefs(upgradePrefs(saved || {})).skin);

describe('opening design style', () => {
  it('is Premium Dark for a new reader', () => {
    expect(DEFAULT_SKIN).toBe('premium');
    expect(DEFAULT_PREFS).toMatchObject({ skin: 'premium', theme: 'dark' });
    expect(resolveSkin('no-such-style')).toBe('premium');
  });
  it('replaces the old default that was saved without being chosen, and leaves the light/dark choice alone', () => {
    expect(upgradePrefs({ skin: 'default', theme: 'light' })).toMatchObject({ skin: 'premium', theme: 'light', skinV: 1 });
  });
  it('keeps a style picked by hand, including the ReadVibe style picked after the upgrade', () => {
    expect(upgradePrefs({ skin: 'lavender' }).skin).toBe('lavender');
    const upgraded = mergePrefs(upgradePrefs({ skin: 'default' }));
    expect(upgradePrefs(mergePrefs(upgraded, { skin: 'default' })).skin).toBe('default');
  });
  it('does not add a style to a server copy that has none', () => {
    expect(upgradePrefs({ goals: { minutes: 20 } })).toEqual({ goals: { minutes: 20 } });
  });
  it('paints the same style before the app loads as after', () => {
    for (const saved of [null, {}, { skin: 'default' }, { skin: 'default', skinV: 1 }, { skin: 'lavender' }, { skin: 'premium', skinV: 1 }]) {
      expect(bootSkin(saved), JSON.stringify(saved)).toBe(appSkin(saved));
    }
    expect(bootSkin('{broken')).toBe('premium');
  });
});
