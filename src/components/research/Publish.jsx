// ─── Publish: venue readiness, simulated peer review, cover letter, AI-use disclosure and exports ─────────────
import React, { useState } from 'react';
import {
  AlertTriangle, Check, CheckCircle2, Circle, Copy, FileDown, FileText, Loader2, Mail, MessageSquareWarning, Plus, ScrollText, X,
} from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { useQuery } from '../../hooks/useAsync';
import { ErrorState, Spinner } from '../ui';

const ICON = { pass: <CheckCircle2 size={15} className="ok" />, warn: <AlertTriangle size={15} className="warn" />, fail: <X size={15} className="bad" />, todo: <Circle size={15} className="todo" /> };
const AI_USES = [['drafting', 'Drafting passages from my notes and sources'], ['language', 'Language and style editing'], ['search', 'Literature search and summaries'], ['analysis', 'Extracting ideas, methods and technologies'], ['citations', 'Formatting citations']];
const EXPORTS = [
  ['docx', 'Word document', 'Editable, with a hanging-indent bibliography'], ['pdf', 'PDF', 'Print-ready, justified layout'], ['tex', 'LaTeX', 'Manuscript with \\cite{} keys and bibliography'],
  ['md', 'Markdown', 'Plain text for Git, Notion or Obsidian'], ['bib', 'BibTeX', 'References for Overleaf, Zotero, JabRef'], ['ris', 'RIS', 'References for EndNote, Mendeley, Zotero'],
];

function Copyable({ text }) {
  const { notify } = useApp();
  return <button className="secondary-button small" onClick={() => navigator.clipboard?.writeText(text).then(() => notify('Copied'))}><Copy size={13} /> Copy</button>;
}

export default function Publish({ project, onUpdate, setStep }) {
  const { notify } = useApp();
  const ready = useQuery(() => api.research.readiness(project.id), [project.id, project.workspace?.venue, project.workspace?.last_integrity?.checked_at, project.progress, project.references.length]);
  const [kw, setKw] = useState('');
  const [busy, setBusy] = useState(null);
  const [review, setReview] = useState(null);
  const [cover, setCover] = useState({ venue_name: '', notes: '', text: '' });
  const [dis, setDis] = useState(null);
  const ws = project.workspace || {};
  const uses = ws.ai_uses || ['language'];
  const keywords = ws.keywords || [];

  const save = async (patch) => {
    onUpdate({ workspace: { ...ws, ...patch } });
    try { await api.research.setWorkspace(project.id, patch); ready.reload(); } catch (err) { notify(err.message, 'error'); }
  };
  const addKw = (k) => { k = k.trim(); if (k && !keywords.includes(k) && keywords.length < 12) save({ keywords: [...keywords, k] }); setKw(''); };
  const filled = ['abstract', 'introduction', 'literature_review', 'methodology', 'results', 'conclusion'].filter((k) => project.sections[k]?.content?.trim()).length;

  const doReview = async () => {
    setBusy('review');
    try { setReview(await api.research.reviewers(project.id)); } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  const doCover = async (e) => {
    e.preventDefault(); setBusy('cover');
    try { const r = await api.research.coverLetter(project.id, { venue_name: cover.venue_name, notes: cover.notes }); setCover((c) => ({ ...c, text: r.text })); } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  const doDisclosure = async () => {
    setBusy('dis');
    try { setDis(await api.research.disclosure(project.id)); } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  const toggleUse = (u) => { save({ ai_uses: uses.includes(u) ? uses.filter((x) => x !== u) : [...uses, u] }).then(() => setDis(null)); };
  const exportAs = async (fmt) => {
    setBusy(fmt);
    try {
      await api.research.export(project.id, fmt);
      notify(`Exported as ${fmt.toUpperCase()}`);
      if (project.status !== 'complete' && filled === 6) { onUpdate({ status: 'review' }); api.research.update(project.id, { status: 'review' }).catch(() => {}); }
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  const toggleManual = (id, v) => {
    onUpdate({ workspace: { ...ws, checks: { ...(ws.checks || {}), [id]: v } } });
    api.research.setWorkspace(project.id, { checks: { [id]: v } }).then(() => ready.reload()).catch((err) => notify(err.message, 'error'));
  };

  const r = ready.data;
  return (
    <div className="rl-publish">
      <section className="rl-panel">
        <div className="results-head">
          <h3><ScrollText size={14} /> Submission readiness</h3>
          {r && <select className="input small" value={r.venue} onChange={(e) => save({ venue: e.target.value })} aria-label="Target venue type">{r.venues.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</select>}
        </div>
        {ready.error && <ErrorState error={ready.error} onRetry={ready.reload} compact />}
        {!r && !ready.error && <div className="ai-loading"><Spinner /> <span>Checking your paper…</span></div>}
        {r && (
          <>
            <div className="rl-ready-head">
              <div className={`rl-score ${r.score >= 80 ? 'good' : r.score >= 55 ? 'mid' : 'low'}`}><strong>{r.score}</strong><small>% ready</small></div>
              <p className="muted">{r.counts.pass} done · {r.counts.warn} to improve · {r.counts.fail} blocking · {r.counts.todo} to do. {r.note}</p>
            </div>
            <ul className="rl-checklist">
              {r.items.map((i) => (
                <li key={i.id} className={i.status}>
                  {i.manual
                    ? <button className="check-btn" role="checkbox" aria-checked={i.status === 'pass'} onClick={() => toggleManual(i.id, i.status !== 'pass')} aria-label={i.label}>{ICON[i.status]}</button>
                    : ICON[i.status]}
                  <div className="grow"><strong>{i.label}</strong><small>{i.detail}</small></div>
                  {i.step && i.status !== 'pass' && <button className="text-button" onClick={() => setStep(i.step === 'publish' ? 'export' : i.step)}>Fix →</button>}
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="rl-kw">
          <strong>Keywords</strong>
          {keywords.map((k) => <span key={k} className="tag tag-default">{k}<button aria-label={`Remove ${k}`} onClick={() => save({ keywords: keywords.filter((x) => x !== k) })}><X size={10} /></button></span>)}
          <form onSubmit={(e) => { e.preventDefault(); addKw(kw); }}><input className="input xs" value={kw} onChange={(e) => setKw(e.target.value)} placeholder="Add keyword" aria-label="Add keyword" /></form>
          {r?.suggested_keywords?.filter((k) => !keywords.includes(k)).slice(0, 5).map((k) => <button key={k} className="chip xs" onClick={() => addKw(k)}><Plus size={10} /> {k}</button>)}
        </div>
      </section>

      <section className="rl-panel">
        <div className="results-head"><h3><MessageSquareWarning size={14} /> Simulated peer review</h3><button className="secondary-button small" onClick={doReview} disabled={!!busy || filled === 0}>{busy === 'review' ? <Loader2 size={13} className="spin" /> : null} {review ? 'Run again' : 'Review my draft'}</button></div>
        {!review && <p className="muted">Two reviewers read your draft the way an editor&apos;s reviewers would, and list strengths, concerns and the questions you should be ready to answer.</p>}
        {review && (
          <div className="rl-reviewers">
            {review.reviewers.map((rv, i) => (
              <article key={i}>
                <header><strong>{rv.role}</strong><span className="tag tag-default">{rv.recommendation}</span></header>
                {rv.strengths?.length > 0 && <><h4>Strengths</h4><ul>{rv.strengths.map((t, n) => <li key={n}>{t}</li>)}</ul></>}
                {rv.concerns?.length > 0 && <><h4>Concerns</h4><ul>{rv.concerns.map((t, n) => <li key={n}>{t}</li>)}</ul></>}
                {rv.questions?.length > 0 && <><h4>Questions for the authors</h4><ul>{rv.questions.map((t, n) => <li key={n}>{t}</li>)}</ul></>}
              </article>
            ))}
            <p className="muted small">{review.note} {review.engine === 'local' ? 'Built from checks on your text, without AI.' : ''}</p>
          </div>
        )}
      </section>

      <section className="rl-panel">
        <h3><Mail size={14} /> Cover letter</h3>
        <form className="rl-form" onSubmit={doCover}>
          <input className="input" value={cover.venue_name} onChange={(e) => setCover({ ...cover, venue_name: e.target.value })} placeholder="Journal or conference name" aria-label="Venue name" />
          <textarea className="input" rows={2} value={cover.notes} onChange={(e) => setCover({ ...cover, notes: e.target.value })} placeholder="Anything the editor should know (optional)" aria-label="Notes for the letter" />
          <button className="secondary-button small" disabled={!!busy}>{busy === 'cover' ? <Loader2 size={13} className="spin" /> : null} Write cover letter</button>
        </form>
        {cover.text && <><textarea className="input" rows={10} value={cover.text} onChange={(e) => setCover({ ...cover, text: e.target.value })} aria-label="Cover letter" /><Copyable text={cover.text} /></>}
      </section>

      <section className="rl-panel">
        <h3><FileText size={14} /> AI-assistance disclosure</h3>
        <p className="muted">Most journals ask authors to state how AI tools were used, and some restrict it. Say what is true, and check your venue&apos;s policy.</p>
        <div className="rl-uses">{AI_USES.map(([id, label]) => <label key={id} className="check-line"><input type="checkbox" checked={uses.includes(id)} onChange={() => toggleUse(id)} /> {label}</label>)}</div>
        <button className="secondary-button small" onClick={doDisclosure} disabled={!!busy}>{busy === 'dis' ? <Loader2 size={13} className="spin" /> : <Check size={13} />} Write disclosure statement</button>
        {dis && <><p className="rl-quote">{dis.text}</p><p className="muted small">{dis.note}</p><Copyable text={dis.text} /></>}
      </section>

      <section className="rl-panel">
        <h3><FileDown size={14} /> Export</h3>
        <p className="muted">{filled} of 6 sections drafted · {project.references.filter((r2) => r2.included).length} references in {project.citation_style} style.</p>
        <div className="export-cards rl-exports">
          {EXPORTS.map(([fmt, label, desc]) => (
            <button key={fmt} className="export-card" onClick={() => exportAs(fmt)} disabled={!!busy || (filled === 0 && !['bib', 'ris'].includes(fmt))}>
              {busy === fmt ? <Loader2 size={22} className="spin" /> : <FileText size={22} />}
              <strong>{label}</strong><small>{desc}</small><span className="format-badge">.{fmt}</span>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
