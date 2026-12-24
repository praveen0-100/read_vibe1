// Renders chapter paragraphs with saved highlights, search matches and read-aloud focus.
import React, { memo, useMemo } from 'react';
import { escapeRegExp } from '../../lib/format';
import { categoryColor } from './ReaderTools';
import { describeMarks, markPresentation } from '../../lib/annotations';
import { looksLikeHeading } from '../../lib/textbook';
import { parseBlock, splitParagraphs } from '../../lib/blocks';
import Block from './Block';

const norm = (s) => s.replace(/\s+/g, ' ').trim();

/** Ranges of `hl.text` inside `para`, including highlights that span paragraph boundaries. */
function highlightRanges(para, hl) {
  const text = norm(hl.text);
  if (!text) return [];
  const idx = para.indexOf(text);
  if (idx >= 0) return [[idx, idx + text.length]];
  if (text.includes(para)) return [[0, para.length]];
  // selection started in this paragraph and continued into the next
  for (let len = Math.min(para.length, text.length) - 1; len >= 16; len--) {
    if (text.startsWith(para.slice(para.length - len))) return [[para.length - len, para.length]];
    if (len < para.length - 400) break;
  }
  // selection ended in this paragraph
  for (let len = Math.min(para.length, text.length) - 1; len >= 16; len--) {
    if (text.endsWith(para.slice(0, len))) return [[0, len]];
    if (len < para.length - 400) break;
  }
  return [];
}

/** Stacked styles (highlight + underline + outline) when present; otherwise the original category colour. */
function markProps(h) {
  const pres = markPresentation(h.marks);
  const note = h.note ? ' has-note' : '';
  const pin = h.pinned ? ' is-pinned' : '';
  return pres ? { className: `hl ${pres.className}${note}${pin}`, style: pres.style } : { className: `hl hl-${categoryColor(h.category)}${note}${pin}` };
}

/** `original`: the untranslated side of a side-by-side page. It carries data-o, so read-aloud and jumps keep using the main text. */
function Paragraph({ text, index, highlights, query, active, lead, heading, docId, original = false, onHighlightClick }) {
  const block = useMemo(() => parseBlock(text), [text]);
  const attrs = original ? { 'data-o': index } : { 'data-p': index };
  const nodes = useMemo(() => {
    if (block) return null;
    const ranges = [];
    highlights.forEach((h) => highlightRanges(text, h).forEach(([s, e]) => ranges.push({ s, e, h })));
    if (query && query.length >= 2) {
      const re = new RegExp(escapeRegExp(query), 'gi');
      let m;
      while ((m = re.exec(text))) ranges.push({ s: m.index, e: m.index + m[0].length, search: true });
    }
    if (!ranges.length) return [text];
    ranges.sort((a, b) => a.s - b.s || (a.search ? -1 : 1));
    const out = [];
    let cursor = 0;
    ranges.forEach((r, i) => {
      if (r.s < cursor) return; // overlapping — keep the first
      if (r.s > cursor) out.push(text.slice(cursor, r.s));
      const content = text.slice(r.s, r.e);
      out.push(r.search
        ? <mark key={`s${i}`} className="search-hit">{content}</mark>
        : (
          <mark key={`h${i}`} data-hl={r.h.id} {...markProps(r.h)}
            title={r.h.note ? `${describeMarks(r.h.marks) || r.h.category}: ${r.h.note}` : (describeMarks(r.h.marks) || r.h.category)} tabIndex={0}
            onClick={(e) => onHighlightClick(r.h, e.currentTarget)} onKeyDown={(e) => e.key === 'Enter' && onHighlightClick(r.h, e.currentTarget)}>
            {content}
          </mark>
        ));
      cursor = r.e;
    });
    if (cursor < text.length) out.push(text.slice(cursor));
    return out;
  }, [block, text, highlights, query, onHighlightClick]);

  if (block) return <Block block={block} docId={docId} index={index} active={active} attrs={attrs} />;

  const isQuote = /^["“].{10,}["”]$/.test(text);
  const isHeading = text.length < 70 && /^#{1,3}\s/.test(text);
  if (isHeading) return <h3 {...attrs} className="in-chapter-heading">{text.replace(/^#+\s*/, '')}</h3>;
  // an unmarked heading keeps its text nodes, so highlights and read-aloud positions still land in it
  if (heading) return <p {...attrs} role="heading" aria-level={3} className={`in-chapter-heading ${active ? 'reading-now' : ''}`}>{nodes}</p>;
  const Tag = isQuote ? 'blockquote' : 'p';
  const isLead = lead && Tag === 'p' && text.split(' ').length <= 70;
  return <Tag {...attrs} className={[active && 'reading-now', isLead && 'lead'].filter(Boolean).join(' ') || undefined}>{nodes}</Tag>;
}

const MemoParagraph = memo(Paragraph);

function ChapterText({ content, highlights, query, activeParagraph, onHighlightClick, dropcap = true, lead = false, docId, original = null }) {
  const paragraphs = useMemo(() => splitParagraphs(content), [content]);
  const beside = useMemo(() => (original ? splitParagraphs(original.content) : null), [original]);
  if (beside) {
    return (
      <div className="article-copy duo-copy">
        {paragraphs.map((p, i) => (
          <div key={i} className={`duo ${parseBlock(p) ? 'duo-block' : ''}`}>
            {beside[i] && !(parseBlock(p)?.kind === 'equation') && (
              <div className="duo-side" lang={original.lang}><MemoParagraph index={i} text={beside[i]} original docId={docId} highlights={highlights} query={query} onHighlightClick={onHighlightClick} /></div>
            )}
            <div className="duo-side duo-main"><MemoParagraph index={i} text={p} docId={docId} highlights={highlights} query={query} active={activeParagraph === i} onHighlightClick={onHighlightClick} /></div>
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className={`article-copy ${dropcap ? 'with-dropcap' : ''}`}>
      {paragraphs.map((p, i) => (
        <MemoParagraph key={i} index={i} text={p} docId={docId} highlights={highlights} query={query} active={activeParagraph === i} lead={lead && i === 0}
          heading={lead && looksLikeHeading(p, paragraphs[i + 1])} onHighlightClick={onHighlightClick} />
      ))}
    </div>
  );
}

export default memo(ChapterText);
