// Flat vector scenes with characters, in the spirit of the reference kits (a person, a device, leaves, floating cards).
// Pure SVG; every colour comes from CSS variables (--accent, --accent-soft…) so each design style repaints them.
import React from 'react';

const SKIN = '#f2c4a0';
const NAVY = 'var(--ill-ink, #2a2a5e)';

/** Big soft backdrop blob and a couple of dots, shared by all scenes. */
function Backdrop() {
  return (
    <g aria-hidden="true">
      <path d="M30 96c0-38 30-68 74-68s88 22 96 58-18 70-70 78S30 140 30 96z" fill="var(--accent-soft, #e8e4ff)" />
      <circle className="ill-dot" cx="30" cy="40" r="4" fill="var(--ill-warm, #ffb86b)" /><circle className="ill-dot" cx="214" cy="30" r="3" fill="var(--accent, #6c6be8)" />
      <circle className="ill-dot" cx="226" cy="120" r="3.5" fill="var(--ill-warm, #ffb86b)" />
    </g>
  );
}

function Plant({ x = 0, y = 0, s = 1, flip = false }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${flip ? -s : s} ${s})`} aria-hidden="true">
      <path className="ill-leaf" d="M0 0c-14-6-18-24-10-40 12 6 18 22 10 40z" fill="var(--ill-leaf, #3f9d7a)" />
      <path className="ill-leaf" d="M0 0c10-10 24-12 34-4-6 12-22 14-34 4z" fill="var(--ill-leaf2, #5cbf97)" />
      <path className="ill-leaf" d="M0 0c-2-14 2-30 8-40 8 12 6 30-8 40z" fill="var(--ill-leaf, #3f9d7a)" opacity=".85" />
    </g>
  );
}

/** A phone / tablet panel with a few lines and optional accent block. */
function Device({ x, y, w, h, children, r = 10 }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <rect width={w} height={h} rx={r} fill="var(--ill-device, #2a2a5e)" />
      <rect x="5" y="5" width={w - 10} height={h - 10} rx={r - 4} fill="var(--panel, #fff)" />
      {children}
    </g>
  );
}

function Lines({ x, y, w, n = 3, gap = 8 }) {
  return Array.from({ length: n }, (_, i) => (
    <rect key={i} className="ill-line" style={{ animationDelay: `${i * 0.18}s` }} x={x} y={Number(y) + i * gap} width={i === n - 1 ? w * 0.6 : w} height="3.4" rx="1.7" fill="var(--ill-ink, #2a2a5e)" opacity={i === 0 ? 0.75 : 0.35} />
  ));
}

function Card({ x, y, w = 56, h = 34, accent = false, delay = 0, children }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <g className="ill-float" style={{ animationDelay: `${delay}s` }}>
        <rect width={w} height={h} rx="8" fill={accent ? 'var(--accent, #6c6be8)' : 'var(--panel, #fff)'} stroke="var(--line, #e3e3f0)" />
        {children}
      </g>
    </g>
  );
}

/** Seated reader: head, hair, torso, legs, arms holding something. */
function Sitter({ x = 0, y = 0, s = 1, hair = '#2a2a5e', top = 'var(--accent, #6c6be8)', pants = '#2a2a5e', holding }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${s})`}>
      <rect x="-4" y="40" width="40" height="5" rx="2.5" fill="var(--ill-warm, #ffb86b)" />
      <path d="M2 45v28M30 45v28" stroke="var(--ill-warm, #ffb86b)" strokeWidth="3" strokeLinecap="round" />
      <path d="M10 34c0-8 5-12 12-12s12 6 12 14v8H10z" fill={top} />
      <path d="M12 44h22l-2 8 18 4v6H12z" fill={pants} transform="translate(-8 -2)" />
      <path d="M32 60l12 8 0 10" stroke={pants} strokeWidth="7" strokeLinecap="round" fill="none" />
      <g className="ill-head">
        <circle cx="20" cy="12" r="10" fill={SKIN} />
        <path d="M9 12c-1-9 6-14 13-12 6 1 9 6 8 12-4-3-9-4-14-3-3 1-6 2-7 3z" fill={hair} />
        <circle cx="20" cy="2" r="5.5" fill={hair} />
      </g>
      {holding}
    </g>
  );
}

function Stander({ x = 0, y = 0, top = 'var(--ill-ink, #2a2a5e)', pants = 'var(--ill-warm, #ff8a5c)', pointing = true }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <path d="M8 58l-2 38h8l4-26 4 26h8l-2-38z" fill={pants} />
      <path d="M6 94h12v6H4zM24 94h12v6H22z" fill="var(--ill-ink, #2a2a5e)" />
      <path d="M4 28c0-8 6-12 14-12s14 4 14 12l-2 32H6z" fill={top} />
      {pointing
        ? <path d="M30 30l-18-14" stroke={top} strokeWidth="7" strokeLinecap="round" fill="none" transform="translate(-24 -2) scale(-1 1) translate(-36 0)" />
        : <path d="M30 32l10 20" stroke={top} strokeWidth="7" strokeLinecap="round" fill="none" />}
      <circle cx="18" cy="8" r="9.5" fill={SKIN} />
      <path d="M8 8c0-8 6-11 12-10 6 1 9 5 8 10-3-2-6-3-10-3-4 0-8 1-10 3z" fill="#1d1d3f" />
    </g>
  );
}

const SCENES = {
  reading: () => (
    <>
      <Backdrop />
      <Plant x="22" y="160" s="1.1" /><Plant x="214" y="162" s="1" flip />
      <Device x="104" y="26" w="82" h="124" r="12">
        <rect x="14" y="16" width="54" height="30" rx="6" fill="var(--accent-soft, #e8e4ff)" />
        <Lines x="14" y="56" w="54" n={4} /><rect className="ill-pulse" x="14" y="92" width="36" height="12" rx="6" fill="var(--accent, #6c6be8)" />
      </Device>
      <Card x="66" y="62" w="52" h="32" accent><Lines x="9" y="9" w="30" n={2} gap={7} /></Card>
      <Card x="170" y="40" w="48" h="30" delay={-2.2}><circle className="ill-pulse" cx="14" cy="15" r="6" fill="var(--ill-warm, #ffb86b)" /><Lines x="26" y="10" w="16" n={2} gap={7} /></Card>
      <Sitter x="10" y="54" s={1.3} hair="#2a2a5e" holding={<g><path d="M24 50l16-6 12 6-16 8z" fill="var(--panel, #fff)" stroke={NAVY} strokeWidth="1.6" /><path className="ill-page" d="M40 44l12 6-12 6z" fill="var(--panel, #fff)" stroke={NAVY} strokeWidth="1.2" strokeLinejoin="round" /><path d="M40 44v14" stroke={NAVY} strokeWidth="1.4" /></g>} />
    </>
  ),
  loading: () => (
    <>
      <Backdrop />
      <Plant x="24" y="162" s="1.05" />
      <Device x="82" y="16" w="92" h="140" r="12">
        <rect x="14" y="18" width="64" height="10" rx="5" fill="var(--accent-soft, #e8e4ff)" />
        <rect x="14" y="18" width="64" height="10" rx="5" fill="var(--accent, #6c6be8)" className="ill-progress" />
        <Lines x="14" y="42" w="64" n={4} /><Lines x="14" y="82" w="64" n={3} />
        <circle cx="46" cy="118" r="8" fill="none" stroke="var(--accent, #6c6be8)" strokeWidth="3" strokeDasharray="14 40" className="ill-spin" />
      </Device>
      <Card x="34" y="56" w="58" h="32" accent><Lines x="9" y="9" w="32" n={2} gap={7} /></Card>
      <Card x="164" y="84" w="56" h="32"><rect x="9" y="9" width="14" height="14" rx="4" fill="var(--ill-warm, #ffb86b)" /><Lines x="28" y="10" w="20" n={2} gap={7} /></Card>
      <Stander x="190" y="54" pointing />
    </>
  ),
  empty: () => (
    <>
      <Backdrop />
      <Plant x="30" y="162" s="1" /><Plant x="210" y="160" s="1.1" flip />
      <Card x="56" y="34" w="92" h="40"><rect x="8" y="9" width="22" height="22" rx="6" fill="var(--accent-soft, #e8e4ff)" /><Lines x="38" y="11" w="44" n={2} gap={9} /></Card>
      <Card x="84" y="86" w="92" h="40" accent><rect x="8" y="9" width="22" height="22" rx="6" fill="#fff" opacity=".35" /><Lines x="38" y="11" w="44" n={2} gap={9} /></Card>
      <Stander x="176" y="52" pointing={false} top="var(--accent, #6c6be8)" />
      <g transform="translate(196 76)" aria-hidden="true"><circle r="11" fill="none" stroke={NAVY} strokeWidth="3.5" /><path d="M8 8l10 10" stroke={NAVY} strokeWidth="4" strokeLinecap="round" /></g>
    </>
  ),
  error: () => (
    <>
      <Backdrop />
      <Plant x="26" y="162" s="1" />
      <g transform="translate(70 30)"><g className="ill-float">
        <path d="M44 0l44 76H0z" fill="var(--ill-warm, #ffb86b)" stroke={NAVY} strokeWidth="3" strokeLinejoin="round" />
        <rect x="41" y="26" width="6" height="30" rx="3" fill={NAVY} /><circle cx="44" cy="65" r="4" fill={NAVY} />
      </g></g>
      <Stander x="170" y="56" pointing top="var(--accent, #6c6be8)" />
    </>
  ),
  audio: () => (
    <>
      <Backdrop />
      <Plant x="24" y="162" s="1" /><Plant x="216" y="162" s="1.05" flip />
      <Card x="84" y="30" w="100" h="54" accent>
        {[10, 22, 34, 46, 58, 70, 82].map((x, i) => <rect key={x} x={x} y={27 - [6, 14, 9, 18, 8, 13, 5][i]} width="5" height={[12, 28, 18, 36, 16, 26, 10][i]} rx="2.5" fill="#fff" opacity=".9" className="ill-eq" style={{ animationDelay: `${i * 0.12}s` }} />)}
      </Card>
      <Card x="104" y="96" w="84" h="32"><circle cx="16" cy="16" r="9" fill="var(--ill-warm, #ffb86b)" /><path d="M13 12l8 4-8 4z" fill="#fff" /><Lines x="32" y="10" w="40" n={2} gap={7} /></Card>
      <Sitter x="14" y="50" s={1.3} hair="#7a3b1d" top="var(--ill-warm, #ff8a5c)" holding={<path d="M8 8a12 12 0 0 1 24 0" stroke={NAVY} strokeWidth="3.5" fill="none" strokeLinecap="round" transform="translate(0 4)" />} />
    </>
  ),
  upload: () => (
    <>
      <Backdrop />
      <Plant x="24" y="162" s="1" /><Plant x="214" y="162" s="1" flip />
      <Device x="96" y="28" w="86" h="118" r="12">
        <rect x="12" y="14" width="62" height="50" rx="8" fill="none" stroke="var(--accent, #6c6be8)" strokeWidth="2.4" strokeDasharray="5 5" />
        <path d="M43 52V30m-8 8l8-8 8 8" stroke="var(--accent, #6c6be8)" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" fill="none" className="ill-float" />
        <Lines x="12" y="76" w="62" n={3} />
      </Device>
      <Card x="52" y="40" w="40" h="50" accent><path d="M10 12h20M10 22h20M10 32h12" stroke="#fff" strokeWidth="3" strokeLinecap="round" /></Card>
      <Stander x="190" y="56" pointing />
    </>
  ),
};

/** scene: reading | loading | empty | error | audio | upload. Decorative by default (pass `label` to announce it). */
export default function Illustration({ scene = 'reading', size = 220, label, className = '' }) {
  const Scene = SCENES[scene] || SCENES.reading;
  return (
    <svg className={`ill ill-${scene} ${className}`} viewBox="0 0 240 180" width={size} height={(size * 180) / 240}
      role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : 'true'} focusable="false">
      <Scene />
    </svg>
  );
}
