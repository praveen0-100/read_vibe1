// The equation renderer (KaTeX) is large, so it loads with the first equation, or when a book with equations is saved offline.
let katex = null;

export function loadKatex() {
  katex ||= Promise.all([import('katex'), import('katex/dist/katex.min.css')]).then(([m]) => m.default);
  katex.catch(() => { katex = null; }); // no connection: the next equation tries again
  return katex;
}

/** The renderer with its letters, so equations also look right without a connection. */
export async function keepKatex() {
  await loadKatex();
  await Promise.all(['1em KaTeX_Main', 'bold 1em KaTeX_Main', 'italic 1em KaTeX_Math', '1em KaTeX_AMS', '1em KaTeX_Size1', '1em KaTeX_Size2', '1em KaTeX_Size3', '1em KaTeX_Size4'].map((f) => document.fonts.load(f)));
}
