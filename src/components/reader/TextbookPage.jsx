// The Textbook reading style's page furniture: running head, side panels and the three-step strip (styles/textbook.css).
import React, { memo, useMemo } from 'react';
import { ArrowRight } from 'lucide-react';
import CoverArt from '../art/CoverArt';
import { useCoverUrl } from '../../lib/covers';
import { keyNumber, keyTerms, progressDots } from '../../lib/textbook';
import { splitParagraphs } from '../../lib/blocks';

export function Panel({ title, tone = 'plain', className = '', aside, children }) {
  return (
    <section className={`tb-panel tb-${tone} ${className}`}>
      <header><h3>{title}</h3>{aside}</header>
      {children}
    </section>
  );
}

export function RunHead({ number, label, topic, book }) {
  return (
    <div className="tb-run">
      <b className="tb-num">{number}</b>
      <span className="tb-where"><strong>{label}</strong> <em>{topic}</em></span>
      <span className="tb-book">{book}</span>
    </div>
  );
}

/** The section's words and cover. The cover is decoration: the caption says so. */
function Glance({ doc, content, lang, onMindMap }) {
  const cover = useCoverUrl(doc.id);
  const terms = useMemo(() => keyTerms(content, lang), [content, lang]);
  return (
    <Panel title="At a glance" tone="tint" className="tb-glance">
      <div className={`tb-stage ${terms.length ? '' : 'bare'}`}>
        <span className="tb-cover">{cover ? <img src={cover} alt="" /> : <CoverArt title={doc.title} />}</span>
        {terms.map((t) => <span key={t.term} className="tb-callout"><b>{t.term}</b><small>{t.count} mentions</small></span>)}
      </div>
      <p className="tb-caption">{terms.length ? 'The words this section uses most. The cover is decoration.' : 'Cover art.'}</p>
      <button className="tb-link" onClick={onMindMap}>Draw a mind map <ArrowRight size={14} /></button>
    </Panel>
  );
}

function KeyNumber({ content, minutes }) {
  const found = useMemo(() => keyNumber(splitParagraphs(content)), [content]);
  const words = useMemo(() => content.split(/\s+/).filter(Boolean).length, [content]);
  return (
    <Panel title={found ? 'Key number' : 'Reading time'} className="tb-key">
      <div className="tb-figure">
        <b className={(found?.value.length || 0) > 5 ? 'long' : ''}>{found ? found.value : minutes}{!found && <i> min</i>}</b>
        <p>{found ? found.text : `${words.toLocaleString()} words in this section.`}</p>
      </div>
    </Panel>
  );
}

function TryIt() {
  return (
    <Panel title="Try it · under a minute" tone="tint" className="tb-try">
      <div className="tb-try-row"><b>60s</b><p>Look away and say the main point of this section in one sentence. Then check it against the text.</p></div>
    </Panel>
  );
}

function ProgressCheck({ index, count, percent }) {
  const on = progressDots(percent);
  return (
    <Panel title="Progress check" tone="ink" aside={<span className="tb-dots" aria-hidden="true">{[1, 2, 3, 4, 5].map((n) => <i key={n} className={n <= on ? 'on' : ''} />)}</span>}>
      <p><b>{Math.round(percent)}% read.</b> Section {index + 1} of {count}.</p>
    </Panel>
  );
}

function Steps({ onSummarize, onQuiz, onOverview }) {
  const steps = [['Summarize', 'Get the key ideas of this section.', onSummarize], ['Quiz me', 'Check what stayed with you.', onQuiz], ['Listen', 'Hear it as an audio overview.', onOverview]];
  return (
    <Panel title="Make it stick" className="tb-steps">
      <div>{steps.map(([name, text, go], i) => <button key={name} onClick={go}><b>{i + 1}</b><strong>{name}</strong><small>{text}</small></button>)}</div>
    </Panel>
  );
}

export const TextbookSide = memo(function TextbookSide({ doc, content, lang, minutes, index, percent, onMindMap, children }) {
  return (
    <aside className="tb-side" aria-label="About this section">
      <Glance doc={doc} content={content} lang={lang} onMindMap={onMindMap} />
      <KeyNumber content={content} minutes={minutes} />
      <ProgressCheck index={index} count={doc.chapter_count} percent={percent} />
      {children}
    </aside>
  );
});

/** What closes a section: the recall exercise, then the three tools. On phones the key number joins them, as there is no side column. */
export function TextbookEnd({ content, minutes, withNumber = false, ...actions }) {
  return <div className="tb-end">{withNumber && <KeyNumber content={content} minutes={minutes} />}<TryIt /><Steps {...actions} /></div>;
}
