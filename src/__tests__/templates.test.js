import { describe, expect, it } from 'vitest';
import { DEFAULT_PREFS, mergePrefs, templateClass } from '../lib/prefs';

describe('reader templates', () => {
  it('gives saved settings without a template the default one', () => {
    expect(mergePrefs({ reading: { paper: 'sepia' } }).reading.template).toBe('graphite');
    expect(mergePrefs({ reading: { template: 'forest' } }).reading.template).toBe('forest');
  });
  it('maps templates to classes, leaves Scenic bare and survives unknown values', () => {
    expect(templateClass('ink')).toBe('tpl tpl-ink');
    expect(templateClass('scenic')).toBe('');
    for (const bad of ['nope', 'toString', undefined, null]) expect(templateClass(bad)).toBe(`tpl tpl-${DEFAULT_PREFS.reading.template}`);
  });
});
