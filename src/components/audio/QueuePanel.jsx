// Up-next queue: reorder by drag or menu, shuffle, repeat, history, and quick-add from the library.
import React, { useState } from 'react';
import { ArrowDown, ArrowUp, ChevronDown, GripVertical, History, ListEnd, ListMusic, ListPlus, ListStart, ListX, Play, Plus, Repeat, Repeat1, Shuffle, Trash2 } from 'lucide-react';
import { useApp } from '../../context/AppContext';
import { playlistActions } from '../../lib/playlists';
import { formatDuration } from '../../lib/format';
import { keyOf, queueActions, queueStore, slim, useQueue } from '../../lib/queue';
import { Menu } from '../ui';
import AlbumArt from './AlbumArt';
import AddBooksSheet from './AddBooksSheet';

const REPEAT_LABEL = { off: 'Repeat off', all: 'Repeat all', one: 'Repeat one' };

/** A book's sections, numbered; picking one plays the book from there. */
function SectionList({ sections, onPick }) {
  return (
    <ol className="q-sections">
      {sections.map((s) => (
        <li key={s.index}>
          <button onClick={() => onPick(s)} title={`Play from “${s.title}”`}>
            <span className="qs-num">{s.index + 1}</span>
            <span className="qs-title">{s.title}</span>
            {s.seconds > 0 && <span className="q-dur">{formatDuration(s.seconds)}</span>}
          </button>
        </li>
      ))}
    </ol>
  );
}

export default function QueuePanel({ current, playing, library = [], onPlay, compact = false }) {
  const { notify } = useApp();
  const { queue, history, shuffle, repeat } = useQueue();
  const [adding, setAdding] = useState(false); // the "Add books" sheet
  const [drag, setDrag] = useState(null);
  const [over, setOver] = useState(null);
  const [open, setOpen] = useState(() => new Set());
  const toggle = (id) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  // queued items saved before sections existed fall back to the library copy of the book
  const sectionsOf = (q) => (q.sections?.length ? q.sections : slim(library.find((b) => b.id === q.id) || q).sections);
  const allOpen = queue.length > 0 && queue.every((q) => open.has(keyOf(q)));
  const toggleAll = () => setOpen(allOpen ? new Set() : new Set(queue.map(keyOf)));
  const remaining = queue.reduce((t, q) => t + (q.duration_seconds || 0), 0);
  const queued = new Set([...queue.map((q) => q.id), current?.id]);
  const suggestions = library.filter((b) => b.status === 'ready' && !queued.has(b.id));
  const RepeatIcon = repeat === 'one' ? Repeat1 : Repeat;

  const saveAsPlaylist = () => {
    const ids = [...new Set([current?.id, ...queue.map((q) => q.id)].filter(Boolean))];
    playlistActions.create(`Queue · ${new Date().toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`, ids);
    notify(`Saved ${ids.length} ${ids.length === 1 ? 'album' : 'albums'} as a playlist`);
  };
  // Deleting is instant but can be taken back from the toast.
  const removeWithUndo = (i) => {
    const item = queue[i];
    queueActions.removeAt(i);
    notify(`Removed “${item.chapter != null ? item.subtitle : item.title}” from the queue`, 'info', { action: { label: 'Undo', onClick: () => { queueActions.add(item); queueActions.move(queueStore.get().queue.length - 1, Math.min(i, queueStore.get().queue.length - 1)); } } });
  };
  const clearWithUndo = () => {
    const all = queue;
    queueActions.clear();
    notify(`Cleared ${all.length} ${all.length === 1 ? 'item' : 'items'} from the queue`, 'info', { action: { label: 'Undo', onClick: () => queueActions.add(all) } });
  };
  const drop = (to) => {
    if (drag != null && drag !== to) queueActions.move(drag, to);
    setDrag(null); setOver(null);
  };

  return (
    <div className="queue-panel">
      <div className="queue-head">
        <h3>Up next</h3>
        {queue.length > 0 && <span className="sub">{queue.length} {queue.length === 1 ? 'album' : 'albums'} · {formatDuration(remaining)}</span>}
        <button className={`q-toggle ${shuffle ? 'on' : ''}`} onClick={queueActions.toggleShuffle} aria-pressed={shuffle} title="Play the queue in random order"><Shuffle size={13} /> Shuffle</button>
        <button className={`q-toggle ${repeat !== 'off' ? 'on' : ''}`} onClick={queueActions.cycleRepeat} title="Cycle repeat mode"><RepeatIcon size={13} /> {REPEAT_LABEL[repeat]}</button>
        {queue.length > 1 && <button className="q-toggle" onClick={queueActions.shuffleUpcoming} title="Reorder the queue randomly"><Shuffle size={13} /> Mix up</button>}
        {(queue.length > 0 || current) && <button className="q-toggle" onClick={saveAsPlaylist} title="Save what is playing and what is queued as a playlist"><ListMusic size={13} /> Save as playlist</button>}
        {queue.length > 0 && <button className="q-toggle danger" onClick={clearWithUndo} title="Remove everything from the queue"><Trash2 size={13} /> Clear queue</button>}
      </div>

      {current && (
        <div className="q-section">
          <div className="eyebrow">NOW PLAYING</div>
          <div className="q-item">
            <div className="q-row current">
              <span className="grip" aria-hidden="true" />
              <button className={`q-fold ${open.has(current.id) ? 'open' : ''}`} onClick={() => toggle(current.id)} disabled={!sectionsOf(current).length}
                aria-expanded={open.has(current.id)} aria-label={`${open.has(current.id) ? 'Collapse' : 'Expand'} sections of ${current.title}`}>
                <ChevronDown size={16} />
              </button>
              <div className="q-main">
                <span className="q-art"><AlbumArt title={current.title} color={current.color} cover={current.cover} size="sm" playing={playing} bare /></span>
                <span><strong>{current.title}</strong><small>{current.tone} narration</small></span>
              </div>
              <span className="q-dur">{formatDuration(current.duration_seconds)}</span>
            </div>
            {open.has(current.id) && <SectionList sections={sectionsOf(current)} onPick={(s) => onPlay(current.id, { chapter: s.index })} />}
          </div>
        </div>
      )}

      <div className="q-section">
        <div className="eyebrow q-eyebrow">NEXT IN QUEUE
          <button className="q-toggle" onClick={() => setAdding(true)} aria-haspopup="dialog"><Plus size={13} /> Add books</button>
          {queue.length > 0 && <button className="text-button" onClick={toggleAll}>{allOpen ? 'Collapse all' : 'Expand all'}</button>}
        </div>
        {queue.length === 0 ? (
          <div className="q-empty"><strong>Your queue is empty</strong>Add albums with “Add to queue” or pick some below{repeat === 'all' ? '. Repeat all will loop what you’ve played.' : '.'}</div>
        ) : (
          <div className="q-list" role="list">
            {queue.map((q, i) => {
              const secs = sectionsOf(q);
              const qk = keyOf(q);
              const expanded = open.has(qk);
              return (
                <div key={qk} role="listitem" className="q-item">
                  <div draggable onDragStart={() => setDrag(i)} onDragEnd={() => { setDrag(null); setOver(null); }}
                    onDragOver={(e) => { e.preventDefault(); setOver(i); }} onDrop={() => drop(i)}
                    className={`q-row ${drag === i ? 'dragging' : ''} ${over === i && drag != null && drag !== i ? 'over' : ''}`}>
                    <span className="grip" aria-hidden="true"><GripVertical size={15} /></span>
                    <button className={`q-fold ${expanded ? 'open' : ''}`} onClick={() => toggle(qk)} disabled={!secs.length || q.chapter != null}
                      aria-expanded={expanded} aria-label={`${expanded ? 'Collapse' : 'Expand'} sections of ${q.title}`} title={expanded ? 'Hide sections' : 'Show sections'}>
                      <ChevronDown size={16} />
                    </button>
                    <button className="q-main" onClick={() => onPlay(q.id, { fromQueue: true, key: qk, chapter: q.chapter ?? null, single: q.chapter != null })} aria-label={`Play ${q.title} now`}>
                      <span className="q-art"><AlbumArt title={q.title} color={q.color} cover={q.cover} size="sm" bare /></span>
                      <span><strong>{q.chapter != null ? q.subtitle : q.title}</strong><small>{q.chapter != null ? `${q.title} · chapter ${q.chapter + 1}` : `${q.tone} · ${q.chapters || '—'} sections`}</small></span>
                    </button>
                    <span className="q-dur">{formatDuration(q.duration_seconds)}</span>
                    <span className="q-move">
                      <button onClick={() => queueActions.move(i, i - 1)} disabled={i === 0} aria-label={`Move ${q.title} up`}><ArrowUp size={14} /></button>
                      <button onClick={() => queueActions.move(i, i + 1)} disabled={i === queue.length - 1} aria-label={`Move ${q.title} down`}><ArrowDown size={14} /></button>
                    </span>
                    <button className="q-delete" onClick={() => removeWithUndo(i)} aria-label={`Remove ${q.title} from the queue`} title="Remove from queue"><Trash2 size={14} /></button>
                    <Menu label={`Options for ${q.title}`} align="right" trigger={<span className="icon-ghost sm">⋯</span>} items={[
                      { label: 'Play now', icon: Play, onClick: () => onPlay(q.id, { fromQueue: true, key: qk, chapter: q.chapter ?? null, single: q.chapter != null }) },
                      { label: 'Play next', icon: ListStart, disabled: i === 0, onClick: () => queueActions.playNext(i) },
                      { label: 'Move to end', icon: ListEnd, disabled: i === queue.length - 1, onClick: () => queueActions.move(i, queue.length - 1) },
                      { label: 'Move up', icon: ArrowUp, disabled: i === 0, onClick: () => queueActions.move(i, i - 1) },
                      { label: 'Move down', icon: ArrowDown, disabled: i === queue.length - 1, onClick: () => queueActions.move(i, i + 1) },
                      '-',
                      { label: 'Remove from queue', icon: Trash2, danger: true, onClick: () => queueActions.removeAt(i) },
                    ]} />
                  </div>
                  {expanded && <SectionList sections={secs} onPick={(s) => onPlay(q.id, { fromQueue: true, key: qk, chapter: s.index })} />}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {!compact && suggestions.length > 0 && (
        <div className="q-section">
          <div className="eyebrow">ADD FROM YOUR LIBRARY</div>
          <div className="q-suggest">
            {suggestions.map((b) => (
              <div key={b.id}>
                <AlbumArt title={b.title} color={b.color} cover={b.document_has_cover ? b.document_id : null} size="md" bare />
                <button className="add-chip" onClick={() => queueActions.add(b)} aria-label={`Add ${b.title} to queue`} title="Add to queue"><Plus size={15} /></button>
                <strong>{b.title}</strong>
              </div>
            ))}
          </div>
          <button className="text-button" onClick={() => queueActions.add(suggestions)}><ListPlus size={13} /> Add all {suggestions.length}</button>
        </div>
      )}

      {!compact && history.length > 0 && (
        <div className="q-section">
          <div className="eyebrow" style={{ display: 'flex', alignItems: 'center', gap: 6 }}><History size={12} /> RECENTLY PLAYED
            <button className="text-button" style={{ marginLeft: 'auto' }} onClick={queueActions.clearHistory}>Clear</button></div>
          <div className="q-list">
            {history.slice(0, 8).map((h) => (
              <div key={h.id} className="q-row">
                <span className="grip" aria-hidden="true" />
                <button className="q-main" onClick={() => onPlay(h.id)}>
                  <span className="q-art"><AlbumArt title={h.title} color={h.color} cover={h.cover} size="sm" bare /></span>
                  <span><strong>{h.title}</strong><small>{h.tone} narration</small></span>
                </button>
                <button className="icon-ghost sm" onClick={() => queueActions.add(h, { next: true })} aria-label={`Play ${h.title} next`} title="Play next"><ListStart size={14} /></button>
                <button className="icon-ghost sm" onClick={() => queueActions.add(h)} aria-label={`Add ${h.title} to queue`} title="Add to queue"><Plus size={14} /></button>
                <button className="icon-ghost sm q-delete" onClick={() => queueActions.forget(h.id)} aria-label={`Remove ${h.title} from history`} title="Remove from history"><Trash2 size={14} /></button>
              </div>
            ))}
          </div>
        </div>
      )}
      {adding && <AddBooksSheet library={library} onClose={() => setAdding(false)} />}
    </div>
  );
}
