import { describe, expect, it } from 'vitest';
import { applyDelta, createSseParser } from '../lib/sse';
import { jumpTarget, paragraphLink } from '../lib/jump';

const bytes = (s) => new TextEncoder().encode(s);

describe('server-sent events', () => {
  it('joins events and characters that arrive cut in half', () => {
    const raw = bytes('data: {"type":"delta","text":"வணக்கம்"}\n\n: keep-alive\n\ndata: {"type":"done"}\n\n');
    const parse = createSseParser();
    const got = [];
    raw.forEach((b) => got.push(...parse(new Uint8Array([b]))));
    expect(got).toEqual([{ type: 'delta', text: 'வணக்கம்' }, { type: 'done' }]);
  });
  it('starts the text again after a reset', () => {
    const text = [{ type: 'delta', text: 'Half' }, { type: 'reset' }, { type: 'status', text: 'x' }, { type: 'delta', text: 'Full' }].reduce(applyDelta, '');
    expect(text).toBe('Full');
  });
});

describe('links to a paragraph', () => {
  it('round-trips through the address', () => {
    const url = new URL(`http://x${paragraphLink({ document_id: 'd', chapter_index: 2, paragraph_index: 0 })}`);
    expect(jumpTarget(url.searchParams)).toEqual({ paragraph: 0 });
    expect(jumpTarget(new URLSearchParams('q=some words'))).toBe('some words');
    expect(jumpTarget(new URLSearchParams(''))).toBeNull();
  });
});
