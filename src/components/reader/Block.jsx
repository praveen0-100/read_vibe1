// A picture, table or equation inside a chapter.
import React, { useEffect, useState } from 'react';
import { ImageOff } from 'lucide-react';
import { api } from '../../api/client';
import { loadKatex } from '../../lib/equations';
import { offline } from '../../lib/offline';

function Equation({ latex }) {
  const [html, setHtml] = useState(null);
  useEffect(() => {
    let live = true;
    loadKatex().then((k) => live && setHtml(k.renderToString(latex, { displayMode: true, throwOnError: false, trust: false, strict: 'ignore' })))
      .catch(() => {}); // the LaTeX itself stays on the page
    return () => { live = false; };
  }, [latex]);
  return html ? <div dangerouslySetInnerHTML={{ __html: html }} /> : <code>{latex}</code>;
}

function Picture({ block, docId }) {
  const [src, setSrc] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    let made = null;
    setFailed(false);
    offline.asset(docId, block.id).catch(() => null).then((blob) => {
      if (!live) return;
      if (blob) made = URL.createObjectURL(blob);
      setSrc(made || api.documents.assetUrl(docId, block.id));
    });
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [docId, block.id]);
  const shape = block.width && block.height ? { width: block.width, height: block.height } : {};
  return (
    <>
      {failed ? <span className="book-missing"><ImageOff size={16} /> This picture could not be loaded.</span>
        : <img src={src || undefined} alt={block.caption || 'Picture from the book'} {...shape} decoding="async" onError={() => src && setFailed(true)} />}
      {block.caption && <figcaption>{block.caption}</figcaption>}
    </>
  );
}

export default function Block({ block, docId, index, active, attrs }) {
  const cls = `book-block book-${block.kind} ${active ? 'reading-now' : ''}`;
  if (block.kind === 'table') {
    const [head, ...rows] = block.rows;
    return (
      <div {...attrs} data-block="table" className={cls} tabIndex={0} role="region" aria-label={`Table ${index + 1}`}>
        <table>
          <thead><tr>{head.map((c, i) => <th key={i} scope="col">{c}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, k) => <td key={k}>{c}</td>)}</tr>)}</tbody>
        </table>
      </div>
    );
  }
  if (block.kind === 'equation') return <div {...attrs} data-block="equation" className={cls}><Equation latex={block.latex} /></div>;
  return <figure {...attrs} data-block="image" className={cls}><Picture block={block} docId={docId} /></figure>;
}
