// A short illustrated "how it works" card on Home, dismissed for good once closed.
import React, { useState } from 'react';
import { Headphones, Sparkles, Upload, X } from 'lucide-react';
import Illustration from '../art/Illustration';

const KEY = 'rv.gettingStarted.closed';
const STEPS = [
  { icon: Upload, title: 'Add a document', text: 'Upload a PDF, EPUB, DOCX or text file and it opens as a book with chapters.' },
  { icon: Sparkles, title: 'Read and ask', text: 'Pick Reader, Zen or Vibe, select any text to ask the AI companion or take a note.' },
  { icon: Headphones, title: 'Listen anywhere', text: 'Turn a book into an audiobook and keep going from the mini player.' },
];

export default function GettingStarted({ onUpload }) {
  const [closed, setClosed] = useState(() => { try { return localStorage.getItem(KEY) === '1'; } catch { return false; } });
  if (closed) return null;
  const close = () => { try { localStorage.setItem(KEY, '1'); } catch { /* storage unavailable */ } setClosed(true); };
  return (
    <section className="getting-started" aria-label="Getting started">
      <button className="gs-close icon-ghost sm" onClick={close} aria-label="Dismiss getting started"><X size={15} /></button>
      <div className="gs-copy">
        <span className="eyebrow">GETTING STARTED</span>
        <h2>Three steps to your first book</h2>
        <ol className="gs-steps">
          {STEPS.map(({ icon: Icon, title, text }, i) => (
            <li key={title}><span className="gs-num">{i + 1}</span><div><strong><Icon size={14} /> {title}</strong><small>{text}</small></div></li>
          ))}
        </ol>
        <button className="primary-button" onClick={onUpload}><Upload size={15} /> Upload a document</button>
      </div>
      <Illustration scene="reading" size={300} className="gs-art" />
    </section>
  );
}
