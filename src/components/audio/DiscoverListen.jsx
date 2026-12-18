// Player for Discover audiobooks and podcasts, in the stock Android (YouTube Music-style) layout:
// big cover, title, a thin seek bar, round play button, and an "Up next" sheet that slides up and down.
// The sheet opens and closes however you like: tap the handle, drag it with a finger or the mouse, scroll the
// trackpad or mouse wheel up / down over it, or press the arrow keys on the handle.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown, ChevronUp, Clock, FastForward, Gauge, Languages, MoreVertical, Pause, Play, Rewind, SkipBack, SkipForward } from 'lucide-react';
import { DISCOVER_LANGS, langOf } from '../../lib/discoverLang';
import { translateTexts } from '../../lib/translateClient';
import { Menu } from '../ui';
import AlbumArt from './AlbumArt';
import PowerSeek from './PowerSeek';

const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];
const SLEEP = [0, 15, 30, 60];
const mins = (s) => (s ? `${Math.max(1, Math.round(s / 60))} min` : '');
const hue = (s = '') => { let h = 0; for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) % 360; return h; };

export default function DiscoverListen({ item, tracks, onClose, trLang = 'off', onTrLang }) {
  const audio = useRef(null);
  const listRef = useRef(null);
  const drag = useRef(null);
  const [i, setI] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [rate, setRate] = useState(1);
  const [sleep, setSleep] = useState(0);
  const [open, setOpen] = useState(false); // the Up next sheet
  const [titles, setTitles] = useState({}); // translated text by original
  const track = tracks[i];
  const last = i >= tracks.length - 1;
  const h = useMemo(() => hue(item.title), [item.title]);

  useEffect(() => {
    if (!audio.current || !track) return;
    setTime(0); setDuration(0);
    audio.current.src = track.url;
    audio.current.playbackRate = rate;
    audio.current.play().catch(() => setPlaying(false));
  }, [track]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!sleep) return undefined;
    const t = setTimeout(() => { audio.current?.pause(); setSleep(0); }, sleep * 60000);
    return () => clearTimeout(t);
  }, [sleep]);

  // translate the visible titles when a language is chosen
  useEffect(() => {
    if (trLang === 'off') { setTitles({}); return undefined; }
    const ctl = new AbortController();
    const src = [...new Set([item.title, item.author, ...tracks.map((t) => t.title)].filter(Boolean))];
    translateTexts(src, trLang, 'en', { signal: ctl.signal }).then((r) => {
      if (!r || ctl.signal.aborted) return;
      setTitles(Object.fromEntries(src.map((s, n) => [s, r.out[n] || s])));
    }).catch(() => {});
    return () => ctl.abort();
  }, [trLang, item, tracks]);
  const tx = (s) => titles[s] || s;

  useEffect(() => { if (open) listRef.current?.querySelector('.on')?.scrollIntoView({ block: 'center' }); }, [open]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') (open ? setOpen(false) : onClose()); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const toggle = () => (audio.current.paused ? audio.current.play() : audio.current.pause());
  const skip = (d) => { audio.current.currentTime = Math.max(0, Math.min(duration || Infinity, audio.current.currentTime + d)); };
  const changeRate = (r) => { setRate(r); audio.current.playbackRate = r; };

  // Scrolling the wheel / trackpad: down opens the sheet, up closes it (once the list is at its top).
  const wheel = (e) => {
    if (Math.abs(e.deltaY) < 4 || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    if (!open && e.deltaY > 0) setOpen(true);
    else if (open && e.deltaY < 0 && (listRef.current?.scrollTop ?? 0) <= 0) setOpen(false);
  };
  // Dragging the handle with a finger or the mouse
  const dragStart = (e) => { drag.current = { y: e.clientY, moved: false }; e.currentTarget.setPointerCapture?.(e.pointerId); };
  const dragMove = (e) => {
    const d = drag.current;
    if (!d) return;
    const dy = e.clientY - d.y;
    if (Math.abs(dy) > 28 && !d.moved) { d.moved = true; setOpen(dy < 0); }
  };
  const dragEnd = () => { const d = drag.current; drag.current = null; if (d && !d.moved) setOpen((o) => !o); };

  const lang = langOf(trLang);
  // Portalled to <body>: inside the page, an animated ancestor would make "fixed" relative to the page and push the sheet off screen.
  return createPortal(
    <div className={`dl ${open ? 'sheet-open' : ''}`} role="dialog" aria-label="Now playing" style={{ '--dl-h': h }} onWheel={wheel}>
      <audio ref={audio} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
        onEnded={() => !last && setI((n) => n + 1)}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)} />

      <header className="dl-top">
        <button className="dl-icon" onClick={onClose} aria-label="Close player"><ChevronDown size={26} /></button>
        <div className="dl-top-title"><small>{item.source === 'podcast' ? 'Podcast' : 'Audiobook'}</small></div>
        <Menu label="Player options" align="right" trigger={<span className="dl-icon"><MoreVertical size={22} /></span>} items={[
          { label: lang ? `Translated to ${lang.label}` : 'Translate titles…', icon: Languages, disabled: true },
          ...(trLang !== 'off' ? [{ label: 'Show original titles', onClick: () => onTrLang?.('off') }] : []),
          ...DISCOVER_LANGS.slice(0, 11).map((l) => ({ label: `${l.label} · ${l.native}`, checked: trLang === l.code, onClick: () => onTrLang?.(l.code) })),
        ]} />
      </header>

      <div className="dl-body">
        <div className="dl-art">
          {item.cover ? <img src={item.cover} alt="" onError={(e) => { e.currentTarget.style.display = 'none'; }} /> : null}
          <div className="dl-art-fallback"><AlbumArt title={item.title} kicker={item.author} color="coral" size="lg" playing={playing} /></div>
        </div>
        <div className="dl-meta">
          <h2>{tx(track?.title) || 'Loading…'}</h2>
          <p>{tx(item.title)} · {tx(item.author)}</p>
        </div>
        <div className="dl-chips">
          <Menu label="Playback speed" align="up" trigger={<span className="dl-chip"><Gauge size={15} /> {rate}×</span>} items={SPEEDS.map((s) => ({ label: `${s}×`, checked: s === rate, onClick: () => changeRate(s) }))} />
          <Menu label="Sleep timer" align="up" trigger={<span className={`dl-chip ${sleep ? 'on' : ''}`}><Clock size={15} /> {sleep ? `${sleep} min` : 'Sleep'}</span>} items={SLEEP.map((m) => ({ label: m ? `${m} minutes` : 'Off', checked: sleep === m, onClick: () => setSleep(m) }))} />
          <Menu label="Translate titles" align="up" trigger={<span className={`dl-chip ${lang ? 'on' : ''}`}><Languages size={15} /> {lang ? lang.label : 'Translate'}</span>} items={[
            { label: 'Original', checked: trLang === 'off', onClick: () => onTrLang?.('off') },
            ...DISCOVER_LANGS.map((l) => ({ label: `${l.label} · ${l.native}`, checked: trLang === l.code, onClick: () => onTrLang?.(l.code) })),
          ]} />
        </div>
        <PowerSeek value={time} max={duration} playing={playing} disabled={!duration} onSeek={(t) => { audio.current.currentTime = t; setTime(t); }} />
        <div className="dl-controls">
          <button onClick={() => skip(-10)} aria-label="Back 10 seconds"><Rewind size={26} /></button>
          <button onClick={() => setI((n) => Math.max(0, n - 1))} disabled={i === 0} aria-label="Previous part"><SkipBack size={28} fill="currentColor" /></button>
          <button className="dl-play" onClick={toggle} aria-label={playing ? 'Pause' : 'Play'}>{playing ? <Pause size={34} fill="currentColor" /> : <Play size={34} fill="currentColor" />}</button>
          <button onClick={() => setI((n) => n + 1)} disabled={last} aria-label="Next part"><SkipForward size={28} fill="currentColor" /></button>
          <button onClick={() => skip(30)} aria-label="Forward 30 seconds"><FastForward size={26} /></button>
        </div>
      </div>

      <section className="dl-sheet" aria-label="Up next">
        <button className="dl-handle" onPointerDown={dragStart} onPointerMove={dragMove} onPointerUp={dragEnd} onPointerCancel={() => { drag.current = null; }}
          onKeyDown={(e) => { if (e.key === 'ArrowUp') { e.preventDefault(); setOpen(true); } if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(false); } }}
          aria-expanded={open} aria-label={open ? 'Hide the list of parts' : 'Show the list of parts'}>
          <i aria-hidden="true" />
          <span>{open ? <ChevronDown size={16} /> : <ChevronUp size={16} />} Up next · part {i + 1} of {tracks.length}</span>
        </button>
        <div className="dl-sheet-head"><small>Playing from</small><strong>{tx(item.title)}</strong></div>
        <ol className="dl-list" ref={listRef}>
          {tracks.map((t, n) => (
            <li key={t.url}>
              <button className={n === i ? 'on' : ''} onClick={() => setI(n)} aria-current={n === i}>
                <span className="dl-n">{n === i && playing ? <i className="dl-eq" aria-hidden="true"><b /><b /><b /></i> : n + 1}</span>
                <em><strong>{tx(t.title)}</strong><small>{tx(item.author)}</small></em>
                <small className="dl-dur">{mins(t.seconds)}</small>
              </button>
            </li>
          ))}
        </ol>
      </section>
    </div>,
    document.body,
  );
}
