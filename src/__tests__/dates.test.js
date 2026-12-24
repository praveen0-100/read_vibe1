import { describe, expect, it } from 'vitest';
import { addDays, isoDay } from '../lib/dates';

describe('calendar dates', () => {
  it('uses the local day, also just after midnight', () => {
    expect(isoDay(new Date(2027, 0, 5, 0, 10))).toBe('2027-01-05');
    expect(isoDay(new Date(2027, 0, 5, 23, 50))).toBe('2027-01-05');
  });
  it('steps across months and years', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
    expect(addDays('2028-03-01', -1)).toBe('2028-02-29');
  });
});
