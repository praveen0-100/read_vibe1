// Seek bar in the stock Android (Material) style: a thin track with the played part filled, a small round knob,
// elapsed / remaining times beneath. Drag, tap, or use the arrow keys; the seek is applied when you let go.
// Vertical swipes and trackpad scrolls pass straight through (touch-action: pan-y), so it never traps the page.
import React, { useRef, useState } from 'react';
import { formatClock } from '../../lib/format';

export default function PowerSeek({ value = 0, max = 1, onSeek, playing = false, disabled = false, remaining = true, label = 'Seek', className = '' }) {
  const ref = useRef(null);
  const [drag, setDrag] = useState(null); // seconds while scrubbing
  const total = Math.max(1, max);
  const shown = drag ?? value;
  const ratio = Math.max(0, Math.min(1, shown / total));

  const at = (e) => {
    const r = ref.current.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * total;
  };
  const down = (e) => {
    if (disabled) return;
    ref.current.setPointerCapture?.(e.pointerId);
    setDrag(at(e));
  };
  const move = (e) => { if (drag != null) setDrag(at(e)); };
  const up = (e) => {
    if (drag == null) return;
    const t = at(e);
    setDrag(null);
    onSeek?.(t);
  };
  const key = (e) => {
    const step = { ArrowLeft: -5, ArrowDown: -5, ArrowRight: 5, ArrowUp: 5, PageDown: -30, PageUp: 30 }[e.key];
    if (step != null) { e.preventDefault(); onSeek?.(Math.max(0, Math.min(total, value + step))); }
    if (e.key === 'Home') { e.preventDefault(); onSeek?.(0); }
    if (e.key === 'End') { e.preventDefault(); onSeek?.(total); }
  };

  return (
    <div className={`powerseek msk ${playing ? 'is-playing' : ''} ${drag != null ? 'is-drag' : ''} ${disabled ? 'is-disabled' : ''} ${className}`}>
      <div ref={ref} className="msk-track" role="slider" tabIndex={disabled ? -1 : 0} aria-label={label} aria-valuemin={0} aria-valuemax={Math.round(total)}
        aria-valuenow={Math.round(shown)} aria-valuetext={`${formatClock(shown)} of ${formatClock(total)}`} aria-disabled={disabled}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => setDrag(null)} onKeyDown={key}>
        <div className="msk-rail"><i style={{ width: `${ratio * 100}%` }} /></div>
        <span className="msk-knob" style={{ left: `${ratio * 100}%` }} aria-hidden="true" />
        {drag != null && <output className="msk-tip" style={{ left: `${ratio * 100}%` }}>{formatClock(shown)}</output>}
      </div>
      <div className="msk-times">
        <span>{formatClock(shown)}</span>
        <span>{remaining ? `-${formatClock(Math.max(0, total - shown))}` : formatClock(total)}</span>
      </div>
    </div>
  );
}
