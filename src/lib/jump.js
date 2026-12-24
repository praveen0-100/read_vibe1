// ─── Opening a book at an exact place ─────────────────────────────────────────
/** Link to one paragraph of a book: `/read/<id>?chapter=2&p=14`. */
export const paragraphLink = ({ document_id: doc, chapter_index: chapter, paragraph_index: p }) => `/read/${doc}?chapter=${chapter}${p == null ? '' : `&p=${p}`}`;

/** What the address bar asks the reader to land on: a paragraph number, a phrase, or nothing. */
export function jumpTarget(params) {
  const p = params.get('p');
  if (p != null && /^\d+$/.test(p)) return { paragraph: Number(p) };
  return params.get('q');
}

/** The paragraph element for a jump target inside a rendered chapter. */
export function findParagraph(root, target) {
  if (!target) return null;
  if (typeof target === 'object') return root.querySelector(`[data-p="${target.paragraph}"]`);
  const low = target.toLowerCase();
  return [...root.querySelectorAll('[data-p]')].find((n) => n.textContent.toLowerCase().includes(low)) || null;
}

/** How much of a book is read (0-100) at a place in it, counted the way the server does. */
export function progressAt(chapters, index, ratio) {
  const total = chapters.reduce((n, c) => n + c.word_count, 0) || 1;
  const before = chapters.slice(0, index).reduce((n, c) => n + c.word_count, 0);
  return Math.min(100, (100 * (before + (chapters[index]?.word_count || 0) * ratio)) / total);
}
