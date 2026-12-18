// The device cache answers a page's first render without touching the network, and a peek can never write.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as swr from '../lib/swrCache';
import { api, peekQuery } from '../api/client';

const jwt = (sub) => `x.${btoa(JSON.stringify({ sub }))}.y`;

describe('stale-while-revalidate peeks', () => {
  beforeEach(async () => { await swr.boot(jwt('user-1')); });

  it('answers a plain read from the cache, synchronously', () => {
    swr.put('/documents{"sort":"recent"}', [{ id: 'd1', title: 'Cached' }]);
    const hit = peekQuery(() => api.documents.list({ sort: 'recent' }));
    expect(hit.data).toEqual([{ id: 'd1', title: 'Cached' }]);
    hit.data[0].title = 'mutated';
    expect(peekQuery(() => api.documents.list({ sort: 'recent' })).data[0].title).toBe('Cached'); // callers get a copy
  });

  it('misses when nothing is stored, and for async loaders', () => {
    expect(peekQuery(() => api.documents.get('nope'))).toBeNull();
    swr.put('/audio/audiobooks{}', [1]);
    expect(peekQuery(async () => api.audio.list())).toBeNull();
  });

  it('never sends a request or a write while peeking', () => {
    const spy = vi.spyOn(window, 'fetch').mockImplementation(() => new Promise(() => {}));
    peekQuery(() => { api.documents.update('d1', { title: 'x' }); api.documents.remove('d1'); fetch('/elsewhere'); return api.health(); });
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });

  it('keeps accounts apart and drops a deleted document', async () => {
    swr.put('/documents/d9{}', { id: 'd9' });
    swr.drop('/documents/d9');
    expect(swr.peek('/documents/d9{}')).toBeUndefined();
    swr.put('/documents/d2{}', { id: 'd2' });
    await swr.boot(jwt('user-2'));
    expect(swr.peek('/documents/d2{}')).toBeUndefined();
  });
});
