// ─── Pictures, tables and equations inside chapter text ──────────────────────
// A special block is one paragraph of the chapter (backend/app/services/blocks.py writes the same three forms):
//   ![caption](asset:<id>#<width>x<height>)      | a | b |\n| --- | --- |\n…      $$ latex $$

const IMAGE = /^!\[([^\]]*)\]\(asset:([0-9a-f]{32})(?:#(\d+)x(\d+))?\)$/;
const RULE = /^\|(?:\s*:?-{3,}:?\s*\|)+$/;

const squash = (s) => s.replace(/\s+/g, ' ').trim();

/** {kind:'image'|'table'|'equation', …} for a special block, null for ordinary text. */
export function parseBlock(paragraph) {
  const p = (paragraph || '').trim();
  if (p.startsWith('![')) {
    const m = p.match(IMAGE);
    return m && { kind: 'image', caption: m[1], id: m[2], width: Number(m[3]) || null, height: Number(m[4]) || null };
  }
  if (p.startsWith('$$') && p.endsWith('$$') && p.length > 4) return { kind: 'equation', latex: p.slice(2, -2).trim() };
  if (!p.startsWith('|')) return null;
  const lines = p.split('\n');
  if (lines.length < 2 || !RULE.test(lines[1].trim())) return null;
  const cells = (line) => line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\([|\\])/g, '$1'));
  return { kind: 'table', rows: lines.filter((_, i) => i !== 1).map(cells) };
}

/** The paragraphs of a chapter. Positions match the server's paragraph numbers. */
export const splitParagraphs = (content) => (content || '').split(/\n\s*\n/).map((p) => (parseBlock(p) ? p.trim() : squash(p))).filter(Boolean);

const ANNOUNCE = {
  en: { image: 'Picture', table: 'A table is shown here.', equation: 'An equation is shown here.' },
  ta: { image: 'படம்', table: 'இங்கே ஒரு அட்டவணை உள்ளது.', equation: 'இங்கே ஒரு சமன்பாடு உள்ளது.' },
};

/** What read-aloud says for a paragraph: a table read cell by cell is noise, so blocks are announced instead. */
export function spokenText(paragraph, lang = 'en') {
  const b = parseBlock(paragraph);
  if (!b) return paragraph;
  const say = ANNOUNCE[lang];
  if (b.kind === 'image') return b.caption ? `${say ? `${say.image}: ` : ''}${b.caption}` : '';
  return say ? say[b.kind] : '';
}

const cellOut = (s) => squash(s).replace(/\\/g, '\\\\').replace(/\|/g, '\\|');

/** The words of a paragraph to translate, and how to put it back together from their translations. */
export function translatable(paragraph) {
  const b = parseBlock(paragraph);
  if (!b) {
    const mark = paragraph.length < 70 ? paragraph.match(/^#{1,3}\s+/)?.[0] || '' : '';
    return { texts: [paragraph.slice(mark.length)], build: ([t]) => mark + squash(t) };
  }
  if (b.kind === 'equation') return { texts: [], build: () => paragraph };
  if (b.kind === 'image') {
    return { texts: b.caption ? [b.caption] : [], build: ([t]) => (t ? paragraph.replace(/^!\[[^\]]*\]/, () => `![${squash(t.replace(/[[\]]/g, ' '))}]`) : paragraph) };
  }
  const width = b.rows[0].length;
  const wordy = b.rows.flat().map((c) => /\p{L}{2}/u.test(c)); // numbers and symbols stay as they are
  return {
    texts: b.rows.flat().filter((_, i) => wordy[i]),
    build: (out) => {
      let next = 0;
      const lines = [];
      let at = 0;
      b.rows.forEach((row, r) => {
        lines.push(`| ${row.map((c) => { const t = wordy[at] ? out[next++] : c; at += 1; return cellOut(t); }).join(' | ')} |`);
        if (r === 0) lines.push(`|${' --- |'.repeat(width)}`);
      });
      return lines.join('\n');
    },
  };
}
