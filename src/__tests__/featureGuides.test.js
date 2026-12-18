import { describe, expect, it, beforeEach } from 'vitest';
import { GUIDES, TOUR, guideFor, loadSeen, saveSeen, resetTips } from '../lib/featureGuides';

describe('feature guides', () => {
  beforeEach(() => { localStorage.clear(); });
  it('matches a guide for every feature route, including nested ones', () => {
    for (const p of ['/discover', '/library', '/audio', '/decks', '/research', '/study', '/notes']) expect(guideFor(p)).toBeTruthy();
    expect(guideFor('/read/abc123').key).toBe('read');
    expect(guideFor('/decks/9').key).toBe('decks');
    expect(guideFor('/')).toBeNull();
    expect(guideFor('/settings')).toBeNull();
  });
  it('has unique keys and non-empty steps', () => {
    const keys = Object.values(GUIDES).map((g) => g.key);
    expect(new Set(keys).size).toBe(keys.length);
    for (const g of Object.values(GUIDES)) expect(g.bullets.length).toBeGreaterThan(1);
    expect(TOUR.length).toBeGreaterThan(2);
  });
  it('remembers what each account has seen and can reset it', () => {
    saveSeen('u1', { tour: 1, discover: 1 });
    expect(loadSeen('u1').discover).toBe(1);
    expect(loadSeen('u2')).toEqual({});
    resetTips('u1');
    expect(loadSeen('u1')).toEqual({});
  });
});
