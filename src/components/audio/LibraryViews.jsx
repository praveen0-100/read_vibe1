// Album grid and playlists for the Audio Studio.
import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDown, ArrowLeft, ArrowUp, Download, Headphones, ListEnd, ListMusic, ListPlus, ListStart, Loader2, Pencil, Play, Plus, Shuffle, Trash2,
} from 'lucide-react';
import { formatDuration, timeAgo } from '../../lib/format';
import { playlistActions, usePlaylists } from '../../lib/playlists';
import { playable, queueActions } from '../../lib/queue';
import { useApp } from '../../context/AppContext';
import { getPlayback } from '../../features/playback/playbackStore';
import { EmptyState, Field, Menu, Modal, ProgressBar } from '../ui';
import AlbumArt, { PlaylistArt } from './AlbumArt';

/** Queue one album (or several) and say what happened. */
export function queueWithFeedback(items, notify, { next = false } = {}) {
  const list = [].concat(items).filter(Boolean);
  const nowId = getPlayback().bookId;
  const ready = list.filter(playable).filter((b) => b.id !== nowId || list.length > 1);
  if (list.length === 1 && list[0].id === nowId) { notify('That audiobook is already playing', 'info'); return; }
  if (!ready.length) { notify('That audiobook isn’t ready yet — it can be queued once it has finished generating', 'warning'); return; }
  queueActions.add(ready, { next });
  const what = ready.length === 1 ? `“${ready[0].title}”` : `${ready.length} albums`;
  notify(next ? `${what} will play next` : `${what} added to the queue`);
}

/** Add to a playlist and say so. */
export function addToPlaylist(list, book, notify) {
  if (list.ids.includes(book.id)) { notify(`Already in “${list.name}”`, 'info'); return; }
  playlistActions.add(list.id, book.id);
  notify(`Added to “${list.name}”`);
}

/** Shared "⋯" menu items for an album. */
export function albumMenuItems(book, { lists, onNewPlaylist, onPlay, notify = () => {}, extra = [] }) {
  const ready = book.status === 'ready';
  return [
    { label: 'Play', icon: Play, disabled: !ready, onClick: () => onPlay(book.id) },
    { label: 'Play next', icon: ListStart, disabled: !ready, onClick: () => queueWithFeedback(book, notify, { next: true }) },
    { label: 'Add to queue', icon: ListEnd, disabled: !ready, onClick: () => queueWithFeedback(book, notify) },
    '-',
    ...lists.map((l) => ({ label: `Add to “${l.name}”${l.ids.includes(book.id) ? ' ✓' : ''}`, icon: ListMusic, disabled: l.ids.includes(book.id), onClick: () => addToPlaylist(l, book, notify) })),
    { label: 'New playlist…', icon: Plus, onClick: () => onNewPlaylist(book.id) },
    ...(extra.length ? ['-', ...extra] : []),
  ];
}

export function NewPlaylistModal({ open, seedBookId, onClose, onCreated }) {
  const [name, setName] = useState('');
  useEffect(() => { if (open) setName(''); }, [open]);
  const create = () => {
    const id = playlistActions.create(name, seedBookId ? [seedBookId] : []);
    onClose();
    onCreated?.(id);
  };
  return (
    <Modal open={open} onClose={onClose} title="New playlist" size="sm"
      footer={<><button className="secondary-button" onClick={onClose}>Cancel</button><button className="primary-button" onClick={create}>Create</button></>}>
      <Field label="Name">
        <input className="input" autoFocus maxLength={60} value={name} onChange={(e) => setName(e.target.value)} placeholder="Evening listening"
          onKeyDown={(e) => e.key === 'Enter' && create()} />
      </Field>
    </Modal>
  );
}

// ─── Albums ───────────────────────────────────────────────────────────────────
export function AlbumGrid({ books, playingId, playing, onPlay, onGenerate, onDelete, onNewPlaylist, onRetry }) {
  const { lists } = usePlaylists();
  const { notify } = useApp();
  if (!books.length) return <EmptyState icon={Headphones} title="Turn a document into an audiobook." description="Generated audiobooks appear here as albums and remember where you stopped." action="Generate audio" onAction={onGenerate} />;
  const ready = books.filter((b) => b.status === 'ready');
  return (
    <div>
      {ready.length > 1 && (
        <div className="pl-actions" style={{ marginTop: 0, marginBottom: 16 }}>
          <button className="primary-button" onClick={() => onPlay(queueActions.playAll(ready))}><Play size={14} fill="currentColor" /> Play all</button>
          <button className="secondary-button" onClick={() => onPlay(queueActions.playAll(ready, { shuffle: true }))}><Shuffle size={14} /> Shuffle</button>
        </div>
      )}
      <div className="album-grid">
        {books.map((b) => {
          const isNow = b.id === playingId;
          return (
            <div key={b.id} className="album-card">
              <div className="art-wrap">
                <AlbumArt title={b.title} kicker={`${b.tone} narration`} color={b.color} cover={b.document_has_cover ? b.document_id : null} playing={isNow && playing} className="hoverable" />
                {b.status === 'ready' && <button className="play-fab" onClick={() => onPlay(b.id)} aria-label={`Play ${b.title}`}><Play size={18} fill="currentColor" /></button>}
              </div>
              <div className="meta">
                <div className="meta-row">
                  <div><strong title={b.title}>{b.title}</strong><small>{b.tone} · {formatDuration(b.duration_seconds)} · {timeAgo(b.created_at)}</small></div>
                  <Menu label={`Options for ${b.title}`} align="right" trigger={<span className="icon-ghost sm">⋯</span>}
                    items={albumMenuItems(b, {
                      lists, onNewPlaylist, onPlay, notify,
                      extra: [
                        ...(b.status === 'failed' && onRetry ? [{ label: 'Try again', icon: Headphones, onClick: () => onRetry(b) }] : []),
                        { label: 'Download script', icon: Download, onClick: () => onDelete.download(b) },
                        { label: 'Delete', icon: Trash2, danger: true, onClick: () => onDelete.remove(b) },
                      ],
                    })} />
                </div>
                {b.status === 'ready' ? <ProgressBar value={b.progress} thin />
                  : b.status === 'failed' ? <span className="status failed" title={b.error || ''}>Couldn’t generate {onRetry && <button className="text-button" onClick={() => onRetry(b)}>Try again</button>}</span>
                  : <span className="status processing"><Loader2 size={12} className="spin" /> Generating…</span>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ─── Playlists ────────────────────────────────────────────────────────────────
export function PlaylistsView({ books, playingId, playing, onPlay, onNewPlaylist, openId, setOpenId }) {
  const { lists } = usePlaylists();
  const { notify } = useApp();
  const [picking, setPicking] = useState(false);
  const byId = useMemo(() => new Map(books.map((b) => [b.id, b])), [books]);
  const resolve = (l) => l.ids.map((id) => byId.get(id)).filter(Boolean);
  const open = lists.find((l) => l.id === openId);
  const [renaming, setRenaming] = useState(null);

  if (open) {
    const items = resolve(open).filter((b) => b.status === 'ready');
    const total = items.reduce((t, b) => t + (b.duration_seconds || 0), 0);
    const commitName = (v) => { playlistActions.rename(open.id, v); setRenaming(null); };
    // rows are shown without albums that are missing or not ready, so moves are translated back to positions in the saved list
    const moveRow = (i, j) => { const from = open.ids.indexOf(items[i].id); const to = open.ids.indexOf(items[j].id); if (from >= 0 && to >= 0) playlistActions.move(open.id, from, to); };
    const pending = resolve(open).filter((b) => b.status !== 'ready');
    const addable = books.filter((b) => b.status === 'ready' && !open.ids.includes(b.id));
    return (
      <div>
        <button className="text-button pl-back" onClick={() => setOpenId(null)}><ArrowLeft size={13} /> All playlists</button>
        <div className="pl-detail-head">
          <PlaylistArt name={open.name} books={items} size="lg" playing={items.some((b) => b.id === playingId) && playing} />
          <div>
            <div className="eyebrow">PLAYLIST</div>
            {renaming === open.id
              ? <input className="pl-name-input" autoFocus defaultValue={open.name} maxLength={60} onBlur={(e) => commitName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') setRenaming(null); }} />
              : <h2>{open.name}</h2>}
            <small className="muted">{items.length} {items.length === 1 ? 'album' : 'albums'} · {formatDuration(total)}</small>
            <div className="pl-actions">
              <button className="primary-button" disabled={!items.length} onClick={() => onPlay(queueActions.playAll(items))}><Play size={14} fill="currentColor" /> Play</button>
              <button className="secondary-button" disabled={!items.length} onClick={() => onPlay(queueActions.playAll(items, { shuffle: true }))}><Shuffle size={14} /> Shuffle</button>
              <button className="secondary-button" disabled={!items.length} onClick={() => queueWithFeedback(items, notify)}><ListPlus size={14} /> Add to queue</button>
              <button className="secondary-button" disabled={!addable.length} onClick={() => setPicking(true)}><Plus size={14} /> Add albums</button>
              <button className="secondary-button" onClick={() => setRenaming(open.id)}><Pencil size={14} /> Rename</button>
              <button className="secondary-button" onClick={() => { playlistActions.remove(open.id); setOpenId(null); }}><Trash2 size={14} /> Delete</button>
            </div>
          </div>
        </div>
        {items.length === 0 ? (
          <div className="q-empty"><strong>No albums in this playlist yet</strong>Use “Add albums” above, or “Add to playlist” in an album’s ⋯ menu.</div>
        ) : (
          <div className="q-list">
            {items.map((b, i) => (
              <div key={b.id} className={`q-row ${b.id === playingId ? 'current' : ''}`}>
                <span className="q-dur" style={{ width: 20, textAlign: 'center' }}>{i + 1}</span>
                <button className="q-main" onClick={() => onPlay(queueActions.playAll(items.slice(i)))}>
                  <span className="q-art"><AlbumArt title={b.title} color={b.color} cover={b.document_has_cover ? b.document_id : null} size="sm" playing={b.id === playingId && playing} bare /></span>
                  <span><strong>{b.title}</strong><small>{b.tone} narration</small></span>
                </button>
                <span className="q-dur">{formatDuration(b.duration_seconds)}</span>
                <Menu label={`Options for ${b.title}`} align="right" trigger={<span className="icon-ghost sm">⋯</span>} items={[
                  { label: 'Play next', icon: ListStart, onClick: () => queueWithFeedback(b, notify, { next: true }) },
                  { label: 'Add to queue', icon: ListEnd, onClick: () => queueWithFeedback(b, notify) },
                  { label: 'Move up', icon: ArrowUp, disabled: i === 0, onClick: () => moveRow(i, i - 1) },
                  { label: 'Move down', icon: ArrowDown, disabled: i === items.length - 1, onClick: () => moveRow(i, i + 1) },
                  '-',
                  { label: 'Remove from playlist', icon: Trash2, danger: true, onClick: () => playlistActions.removeItem(open.id, b.id) },
                ]} />
              </div>
            ))}
          </div>
        )}
        {pending.length > 0 && <p className="muted small" style={{ marginTop: 12 }}>{pending.length} more {pending.length === 1 ? 'album is' : 'albums are'} still generating and will appear here when ready.</p>}
        {picking && <PlaylistPicker books={addable} name={open.name} onClose={() => setPicking(false)}
          onAdd={(ids) => { playlistActions.add(open.id, ids); notify(`Added ${ids.length} ${ids.length === 1 ? 'album' : 'albums'} to “${open.name}”`); setPicking(false); }} />}
      </div>
    );
  }

  return (
    <div>
      <div className="pl-actions" style={{ marginTop: 0, marginBottom: 16 }}>
        <button className="primary-button" onClick={() => onNewPlaylist(null)}><Plus size={14} /> New playlist</button>
      </div>
      {lists.length === 0 ? (
        <EmptyState icon={ListMusic} title="Make your first playlist" description="Group audiobooks into playlists — play them in order, shuffle them, or send them to the queue." action="New playlist" onAction={() => onNewPlaylist(null)} />
      ) : (
        <div className="album-grid">
          {lists.map((l) => {
            const items = resolve(l);
            const isNow = items.some((b) => b.id === playingId);
            return (
              <div key={l.id} className="album-card">
                <div className="art-wrap">
                  <PlaylistArt name={l.name} books={items} playing={isNow && playing} className="hoverable" />
                  <button className="play-fab" onClick={() => onPlay(queueActions.playAll(items.filter((b) => b.status === 'ready')))} disabled={!items.some((b) => b.status === 'ready')} aria-label={`Play ${l.name}`}><Play size={18} fill="currentColor" /></button>
                </div>
                <div className="meta">
                  <div className="meta-row">
                    <button style={{ textAlign: 'left', flex: 1, minWidth: 0 }} onClick={() => setOpenId(l.id)}>
                      <strong title={l.name}>{l.name}</strong><small>{items.length} {items.length === 1 ? 'album' : 'albums'}</small>
                    </button>
                    <Menu label={`Options for ${l.name}`} align="right" trigger={<span className="icon-ghost sm">⋯</span>} items={[
                      { label: 'Open', icon: ListMusic, onClick: () => setOpenId(l.id) },
                      { label: 'Add to queue', icon: ListEnd, disabled: !items.length, onClick: () => queueWithFeedback(items, notify) },
                      '-',
                      { label: 'Delete playlist', icon: Trash2, danger: true, onClick: () => playlistActions.remove(l.id) },
                    ]} />
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** Pick several albums to add to a playlist at once. */
function PlaylistPicker({ books, name, onClose, onAdd }) {
  const [sel, setSel] = useState([]);
  const toggle = (id) => setSel((l) => (l.includes(id) ? l.filter((x) => x !== id) : [...l, id]));
  return (
    <Modal open onClose={onClose} title={`Add to “${name}”`} size="md"
      footer={<><button className="secondary-button" onClick={onClose}>Cancel</button><button className="primary-button" disabled={!sel.length} onClick={() => onAdd(sel)}>Add {sel.length || ''}</button></>}>
      <ul className="ab-list">
        {books.map((b) => (
          <li key={b.id}>
            <label className={`ab-row ${sel.includes(b.id) ? 'on' : ''}`}>
              <input type="checkbox" checked={sel.includes(b.id)} onChange={() => toggle(b.id)} />
              <AlbumArt title={b.title} color={b.color} cover={b.document_has_cover ? b.document_id : null} size="xs" bare />
              <span className="ab-text"><strong>{b.title}</strong><small>{b.tone} narration · {formatDuration(b.duration_seconds)}</small></span>
            </label>
          </li>
        ))}
      </ul>
    </Modal>
  );
}
