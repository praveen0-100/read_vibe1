// Generated flat-illustration book art: a sky, a sun or moon, and one of five scenes, all chosen from the title so a book
// always gets the same jacket. Shown only under the design styles (CSS hides it in the default look).
import React from 'react';

function hash(s = '') {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

const SCENES = [
  // hills and a sun
  (c) => (<><circle cx="70" cy="42" r="15" fill={c.sun} /><path d="M0 120c30-30 60-34 100-8v40H0z" fill={c.a} /><path d="M40 130c34-22 70-24 100 0v30H40z" fill={c.b} /></>),
  // city
  (c) => (<><circle cx="26" cy="38" r="11" fill={c.sun} /><rect x="14" y="86" width="26" height="74" fill={c.a} /><rect x="44" y="64" width="30" height="96" fill={c.b} /><rect x="78" y="94" width="24" height="66" fill={c.a} />{[70, 82, 94, 106].map((y) => <rect key={y} x="52" y={y} width="5" height="6" fill={c.sun} opacity=".8" />)}</>),
  // leaves
  (c) => (<><circle cx="76" cy="36" r="12" fill={c.sun} /><path d="M20 160c-6-40 6-70 34-86 4 40-8 70-34 86z" fill={c.a} /><path d="M60 160c-2-30 12-56 38-66-2 32-14 54-38 66z" fill={c.b} /></>),
  // waves
  (c) => (<><circle cx="30" cy="40" r="13" fill={c.sun} /><path d="M0 98c20-14 40 14 60 0s40-14 60 0v62H0z" fill={c.a} /><path d="M0 124c20-14 40 14 60 0s40-14 60 0v36H0z" fill={c.b} /></>),
  // arch and path
  (c) => (<><circle cx="78" cy="34" r="10" fill={c.sun} /><path d="M20 160V96a40 40 0 0 1 80 0v64z" fill={c.a} /><path d="M44 160V104a16 16 0 0 1 32 0v56z" fill={c.b} /></>),
];

export default function CoverArt({ title = '', className = '' }) {
  const h = hash(title);
  const hue = h % 360;
  const c = {
    sky: `hsl(${hue} 70% 90%)`,
    a: `hsl(${(hue + 18) % 360} 58% 46%)`,
    b: `hsl(${(hue + 200) % 360} 52% 30%)`,
    sun: `hsl(${(hue + 48) % 360} 95% 66%)`,
  };
  const Scene = SCENES[(h >>> 7) % SCENES.length];
  return (
    <svg className={`cover-art ${className}`} viewBox="0 0 120 160" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">
      <rect width="120" height="160" fill={c.sky} />
      <Scene {...c} />
    </svg>
  );
}
