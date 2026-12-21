// ─── Idea Lab: from a rough idea to questions, hypotheses, gaps and a method, grounded in the collected sources ──
import React, { useState } from 'react';
import { AlertTriangle, Compass, Copy, FlaskConical, Lightbulb, Loader2, Plus, Sparkles, Target } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';

function List({ title, icon: Icon, items, onCopy }) {
  if (!items?.length) return null;
  return (
    <section className="rl-panel">
      <h3><Icon size={14} /> {title}</h3>
      <ul className="rl-list">
        {items.map((t, i) => (
          <li key={i}><span>{t}</span><button className="icon-ghost sm" onClick={() => onCopy(t)} aria-label="Copy"><Copy size={12} /></button></li>
        ))}
      </ul>
    </section>
  );
}

export default function IdeaLab({ project, onUpdate }) {
  const { notify } = useApp();
  const [focus, setFocus] = useState('');
  const [busy, setBusy] = useState(false);
  const [plan, setPlan] = useState(project.workspace?.ideas || null);
  const keywords = project.workspace?.keywords || [];
  const copy = (t) => navigator.clipboard?.writeText(t).then(() => notify('Copied'));

  const run = async (e) => {
    e?.preventDefault();
    setBusy(true);
    try {
      const out = await api.research.ideas(project.id, focus);
      setPlan(out);
      onUpdate({ workspace: { ...project.workspace, ideas: out, keywords: project.workspace?.keywords?.length ? project.workspace.keywords : (out.keywords || []).slice(0, 6) } });
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };
  const addKeyword = async (k) => {
    if (keywords.includes(k) || keywords.length >= 8) return;
    const next = [...keywords, k];
    onUpdate({ workspace: { ...project.workspace, keywords: next } });
    api.research.setWorkspace(project.id, { keywords: next }).catch((err) => notify(err.message, 'error'));
  };

  return (
    <div className="rl-idea">
      <div className="rl-intro">
        <Lightbulb size={18} />
        <p>Start with the idea you have. The Idea Lab turns it into <strong>research questions, hypotheses, gaps and a method</strong>, using what your collected sources say. Gaps come from evidence: limitations the authors wrote, and concepts no source studies together.</p>
      </div>
      <form className="rl-form row" onSubmit={run}>
        <input className="input" value={focus} onChange={(e) => setFocus(e.target.value)} placeholder="Optional focus: a population, a technology, a constraint…" aria-label="Focus" maxLength={600} />
        <button className="primary-button" disabled={busy}>{busy ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />} {plan ? 'Regenerate plan' : 'Build research plan'}</button>
      </form>
      {!plan && !busy && <p className="muted">Tip: capture a few web pages or add references first. The more evidence the Lab has, the more specific the gaps.</p>}
      {plan && (
        <>
          <p className="muted small">
            {plan.engine === 'ai' ? 'Written by AI from your sources' : 'Built locally from your sources'} · {plan.evidence_used} source{plan.evidence_used === 1 ? '' : 's'} used. Treat it as a starting point, not a finding.
          </p>
          {plan.contribution && <section className="rl-panel accent"><h3><Target size={14} /> Draft contribution statement</h3><p>{plan.contribution}</p><button className="text-button" onClick={() => copy(plan.contribution)}><Copy size={12} /> Copy</button></section>}
          <div className="rl-grid">
            <List title="Research questions" icon={Compass} items={plan.research_questions} onCopy={copy} />
            <List title="Hypotheses" icon={FlaskConical} items={plan.hypotheses} onCopy={copy} />
            <List title="Gaps in the evidence" icon={AlertTriangle} items={plan.gaps} onCopy={copy} />
            <List title="Novelty angles" icon={Lightbulb} items={plan.novelty_angles} onCopy={copy} />
          </div>
          {plan.methods?.length > 0 && (
            <section className="rl-panel">
              <h3><FlaskConical size={14} /> Suggested methods</h3>
              <ul className="rl-list">{plan.methods.map((m) => <li key={m.name}><span><strong>{m.name}</strong>. {m.why}</span></li>)}</ul>
            </section>
          )}
          {plan.keywords?.length > 0 && (
            <section className="rl-panel">
              <h3>Keywords</h3>
              <div className="rl-chips">{plan.keywords.map((k) => (
                <button key={k} className={`chip ${keywords.includes(k) ? 'on' : ''}`} onClick={() => addKeyword(k)} disabled={keywords.includes(k)}>{keywords.includes(k) ? '✓' : <Plus size={11} />} {k}</button>
              ))}</div>
              <small className="muted">Click to add to your submission keywords.</small>
            </section>
          )}
          <List title="Risks to plan for" icon={AlertTriangle} items={plan.risks} onCopy={copy} />
        </>
      )}
    </div>
  );
}
