import { beforeEach, describe, expect, it, vi } from 'vitest';

let q;
let pl;
let sync;
beforeEach(async () => {
  localStorage.clear();
  vi.resetModules();
  q = await import('../lib/queue');
  pl = await import('../lib/playlists');
  sync = await import('../features/playback/playbackSync');
});

describe('queue fixes', () => {
  it('refuses albums that are still generating or failed', () => {
    expect(q.queueActions.add({ id: 'a', title: 'A', status: 'processing' })).toBe(0);
    expect(q.queueActions.add([{ id: 'b', status: 'failed' }, { id: 'c', title: 'C', status: 'ready' }])).toBe(1);
    expect(q.getQueue().queue.map((x) => x.id)).toEqual(['c']);
  });

  it('time-stamps local edits even before sync has started, so an older server copy cannot wipe them', async () => {
    q.queueActions.add({ id: 'new', title: 'Added offline', status: 'ready' });
    const stamped = JSON.parse(localStorage.getItem('readvibe.sync.v1')).updatedAt;
    expect(stamped).toBeGreaterThan(0);
    const saveState = vi.fn(async () => ({ applied: true }));
    const stop = sync.startPlaybackSync({ state: async () => ({ client_updated_at: stamped - 1000, queue: { queue: [] }, playlists: [] }), saveState }, { debounce: 0 });
    await new Promise((r) => setTimeout(r, 10));
    stop();
    expect(q.getQueue().queue.map((x) => x.id)).toEqual(['new']);
    expect(saveState).toHaveBeenCalled();
  });

  it('a playlist keeps every added album', () => {
    const id = pl.playlistActions.create('Mix', ['a']);
    pl.playlistActions.add(id, ['b', 'c', 'a']);
    expect(pl.playlistStore.get().lists[0].ids).toEqual(['a', 'b', 'c']);
  });
});
