import { beforeEach, describe, expect, it, vi } from 'vitest';

const synthesize = vi.fn();
vi.mock('../api/client', () => ({ api: { tts: { synthesize: (...a) => synthesize(...a) } } }));
const { configureSpeech, plainWords, sayAloud, speechParts, stopAloud } = await import('../lib/sayAloud');

const players = [];
class FakeAudio {
  constructor() { this.dataset = {}; players.push(this); }

  play() { this.playing = true; return Promise.resolve(); }

  pause() { this.playing = false; }
}
const tick = () => new Promise((r) => { setTimeout(r, 0); });

beforeEach(() => {
  globalThis.Audio = FakeAudio;
  synthesize.mockReset().mockImplementation((t) => Promise.resolve({ mime: 'audio/mpeg', audio: btoa(String(t.length)) }));
  configureSpeech({ engine: 'natural', naturalVoice: 'edge:en-IN-PrabhatNeural', langVoices: { ta: 'edge:ta-IN-ValluvarNeural' }, rate: 1 });
  stopAloud();
});

describe('sayAloud', () => {
  it('speaks with the listener’s natural voice, part after part, then says it is done', async () => {
    const end = vi.fn();
    sayAloud(`${'A sentence of words here. '.repeat(30)}`, { onEnd: end });
    await tick();
    expect(synthesize.mock.calls[0][1]).toBe('edge:en-IN-PrabhatNeural');
    const p = players[0];
    for (let i = 0; i < 5 && !end.mock.calls.length; i++) { p.onended?.(); await tick(); } // eslint-disable-line no-await-in-loop
    expect(end).toHaveBeenCalledTimes(1);
    expect(synthesize.mock.calls.map((c) => c[0]).join(' ')).toBe('A sentence of words here. '.repeat(30).trim());
  });

  it('gives Tamil text the Tamil voice', async () => {
    sayAloud('மழை மெதுவாகத் தொடங்கியது.');
    await tick();
    expect(synthesize.mock.calls[0][1]).toBe('edge:ta-IN-ValluvarNeural');
  });

  it('stops at once, and a stopped one never reports the end', async () => {
    const end = vi.fn();
    const stop = sayAloud('Stop me please.', { onEnd: end });
    await tick();
    stop();
    expect(players[0].playing).toBe(false);
    expect(end).not.toHaveBeenCalled();
  });
});

describe('what is spoken', () => {
  it('leaves Markdown marks out', () => {
    expect(plainWords('## Title\n- **Bold** and `code` in [a link](http://x.y)').replace(/\s+/g, ' ').trim()).toBe('Title Bold and code in a link');
  });
  it('never makes a part longer than the limit', () => {
    const parts = speechParts('word '.repeat(400), 100);
    expect(parts.every((p) => p.length <= 100)).toBe(true);
    expect(parts.join(' ')).toBe('word '.repeat(400).trim());
  });
});
