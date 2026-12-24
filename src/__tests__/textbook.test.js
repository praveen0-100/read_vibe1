import { describe, expect, it } from 'vitest';
import { inkOf, keyNumber, keyTerms, looksLikeHeading, progressDots } from '../lib/textbook';
import { DEFAULT_PREFS, READING_STYLES, upgradePrefs } from '../lib/prefs';

describe('textbook panels', () => {
  it('cycles four inks', () => {
    expect([0, 1, 2, 3, 4].map(inkOf)).toEqual([0, 1, 2, 3, 0]);
  });

  it('quotes a figure with the sentence that states it', () => {
    expect(keyNumber(['Nothing here.', 'Dr. Lee measured it twice. The correlation was 0.51 among cadets. Then they left.']))
      .toEqual({ value: '0.51', text: 'The correlation was 0.51 among cadets.' });
  });

  it('shows no number when the section states none worth showing', () => {
    expect(keyNumber(['No figures at all.', 'He had 2 dogs.'])).toBeNull();
    expect(keyNumber(['Copyright 1998 by the author.', 'See page 214.', 'Model A113 and 12/05.'])).toBeNull();
  });

  it('cuts a long sentence but keeps the number in it', () => {
    const { text } = keyNumber([`${'word '.repeat(80)}about 40% of readers ${'again '.repeat(80)}.`]);
    expect(text).toContain('40%');
    expect(text.length).toBeLessThan(170);
    expect(text.startsWith('…') && text.endsWith('…')).toBe(true);
  });

  it('counts the words a section repeats, English only', () => {
    const text = 'Memory fades. Memory returns. The memory of Thorndike. Thorndike and Thorndike’s cadets.';
    expect(keyTerms(text)).toEqual([{ term: 'Thorndike', count: 3 }, { term: 'Memory', count: 3 }]);
    expect(keyTerms(text, 'ta')).toEqual([]);
  });

  it('spots a heading that lost its marks, but not dialogue, sentences or lists', () => {
    const body = 'A brand with one excellent product is trusted across its whole range.';
    expect(looksLikeHeading('In real life', body)).toBe(true);
    expect(looksLikeHeading('He sat down.', body)).toBe(false);
    expect(looksLikeHeading('“Was she calm?”', body)).toBe(false);
    expect(looksLikeHeading('* * *', body)).toBe(false);
    expect(looksLikeHeading('Milk', 'Eggs')).toBe(false);
    expect(looksLikeHeading('In real life', undefined)).toBe(false);
  });

  it('fills progress dots', () => {
    expect([0, 1, 50, 100].map(progressDots)).toEqual([0, 1, 3, 5]);
  });
});

describe('moving to the textbook style', () => {
  const up = (reading) => upgradePrefs({ reading }).reading;
  it('is the default', () => {
    expect(DEFAULT_PREFS.reading.bookStyle).toBe('textbook');
    expect(READING_STYLES.textbook.label).toBe('Textbook');
  });
  it('moves every stored style once', () => {
    expect(up({ styleV: 2, bookStyle: 'classic', paper: 'sepia', font: 'serif', fontSize: READING_STYLES.classic.fontSize }))
      .toMatchObject({ bookStyle: 'textbook', paper: 'white', font: 'sourcesans', fontSize: READING_STYLES.textbook.fontSize, styleV: 3 });
    expect(up({ styleV: 3, bookStyle: 'classic' }).bookStyle).toBe('classic');
  });
  it('keeps what a reader set for their eyes', () => {
    expect(up({ styleV: 2, bookStyle: 'encyclopedia', paper: 'night', font: 'dyslexic', fontSize: 24 }))
      .toMatchObject({ bookStyle: 'textbook', paper: 'night', font: 'dyslexic', fontSize: 24 });
  });
});
