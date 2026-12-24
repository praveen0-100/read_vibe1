import { describe, expect, it } from 'vitest';
import { createOutbox, newId } from '../lib/outbox';

const apiError = (status) => Object.assign(new Error('x'), { name: 'ApiError', status });
function setup({ stored = [] } = {}) {
  const world = { online: true, fail: null, sent: [], results: [], who: 'a', rows: new Map(stored.map((o) => [o.n, o])) };
  const storage = { all: async () => [...world.rows.values()].map((o) => structuredClone(o)), put: async (o) => { world.rows.set(o.n, structuredClone(o)); }, remove: async (n) => { world.rows.delete(n); } };
  const make = () => createOutbox({
    storage, account: () => world.who, isOnline: () => world.online, onSynced: (r) => world.results.push(r),
    send: async (op) => { const status = world.fail?.(op); if (status != null) throw apiError(status); world.sent.push(op); return { ...op.item, server: true }; },
  });
  return { world, box: make(), make };
}
const create = (id, extra) => ({ kind: 'highlight', action: 'create', id, doc: 'd', item: { id, text: id }, ...extra });

describe('outbox', () => {
  it('sends at once when the server answers', async () => {
    const { world, box } = setup();
    expect(await box.write(create('1'))).toMatchObject({ id: '1', server: true });
    expect(box.count()).toBe(0);
    expect(world.sent).toHaveLength(1);
  });
  it('keeps changes made offline, shows them, and sends them in order after a reload', async () => {
    const { world, box, make } = setup();
    world.online = false;
    await box.write(create('1'));
    await box.write({ kind: 'highlight', action: 'update', id: '1', doc: 'd', patch: { note: 'n' } });
    await box.write({ kind: 'highlight', action: 'remove', id: 'old', doc: 'd' });
    expect(box.apply('highlight', [{ id: 'old' }], 'd')).toEqual([{ id: '1', text: '1', note: 'n' }]);
    expect(box.apply('highlight', [{ id: 'old' }], 'other')).toEqual([{ id: 'old' }]);
    const reopened = make();
    await reopened.ready;
    expect(reopened.count()).toBe(3);
    world.online = true;
    await reopened.flush();
    expect(world.sent.map((o) => o.action)).toEqual(['create', 'update', 'remove']);
    expect(world.rows.size).toBe(0);
    expect(world.results).toEqual([{ sent: 3, refused: [] }]);
  });
  it('queues when the server is unreachable but reports a refusal straight away', async () => {
    const { world, box } = setup();
    world.fail = () => 503;
    expect(await box.write(create('1'))).toEqual({ id: '1', text: '1' });
    expect(box.count()).toBe(1);
    await box.flush();
    expect(box.count()).toBe(1);
    const other = setup();
    other.world.fail = () => 422;
    await expect(other.box.write(create('1'))).rejects.toMatchObject({ status: 422 });
    expect(other.box.count()).toBe(0);
  });
  it('keeps only the latest reading position of a book', async () => {
    const { world, box } = setup();
    world.online = false;
    for (const r of [0.1, 0.5]) await box.write({ kind: 'progress', action: 'update', doc: 'd', body: { chapter_index: 1, scroll_ratio: r } });
    expect(box.count()).toBe(1);
    expect(box.place('d')).toEqual({ chapter_index: 1, scroll_ratio: 0.5 });
    expect(box.place('e')).toBeNull();
  });
  it('goes on past a change the server refuses, and tells about it', async () => {
    const { world, box } = setup();
    world.online = false;
    await box.write(create('gone'));
    await box.write({ kind: 'note', action: 'remove', id: 'x' });
    await box.write(create('fine'));
    world.online = true;
    world.fail = (o) => (o.id === 'fine' ? null : 404);
    await box.flush();
    expect(world.sent.map((o) => o.id)).toEqual(['fine']);
    expect(world.results[0].refused.map((o) => o.id)).toEqual(['gone']);
    expect(box.count()).toBe(0);
  });
  it('never sends one account’s changes as another', async () => {
    const { world, box } = setup();
    world.online = false;
    await box.write(create('1'));
    world.who = 'b';
    world.online = true;
    await box.flush();
    expect(world.sent).toHaveLength(0);
    expect(box.count()).toBe(0);
    expect(world.rows.size).toBe(1);
    expect(newId()).toMatch(/^[0-9a-f]{32}$/);
  });
});
