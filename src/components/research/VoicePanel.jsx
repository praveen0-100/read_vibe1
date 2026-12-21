// ─── Natural voice: style analysis and a careful edit that never changes claims, numbers or citations ─────────
import React, { useEffect, useState } from 'react';
import { Check, Feather, Info, Loader2, Wand2, X } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { Segmented } from '../ui';

const METRIC_LABELS = {
  avg_sentence_words: ['Average sentence', 'words'], rhythm_variation: ['Rhythm variation', ''], lexical_variety: ['Word variety', ''],
  passive_share: ['Passive sentences', ''], transition_openers: ['Connective openers', 'sentences'], specifics_per_100_words: ['Numbers & citations', 'per 100 words'], reading_grade: ['Reading grade', ''],
};

export default function VoicePanel({ project, sectionKey, text, onApply, onClose, saved }) {
  const { notify } = useApp();
  const [analysis, setAnalysis] = useState(null);
  const [level, setLevel] = useState('standard');
  const [notes, setNotes] = useState(project.workspace?.voice_notes || '');
  const [busy, setBusy] = useState(null);
  const [edit, setEdit] = useState(null);

  const analyze = async () => {
    if (text.trim().split(/\s+/).length < 40) { setAnalysis({ score: null, note: 'Write at least a short paragraph to see a style report.', issues: [], metrics: {} }); return; }
    setBusy('analyze');
    try { setAnalysis(await api.research.voiceAnalyze(project.id, { text })); } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  useEffect(() => { setEdit(null); analyze(); }, [sectionKey]); // eslint-disable-line

  const polish = async () => {
    setBusy('polish');
    try {
      if (notes !== (project.workspace?.voice_notes || '')) api.research.setWorkspace(project.id, { voice_notes: notes }).catch(() => {});
      setEdit(await api.research.voicePolish(project.id, { text, level, style_notes: notes }));
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  const apply = () => { onApply(edit.text); setAnalysis(edit.after); setEdit(null); notify('Edit applied. The earlier text is in version history'); };
  const tone = (s) => (s == null ? '' : s >= 80 ? 'good' : s >= 60 ? 'mid' : 'low');

  return (
    <section className="rl-voice" aria-label="Natural voice">
      <header>
        <h3><Feather size={15} /> Natural voice</h3>
        <button className="icon-ghost sm" onClick={onClose} aria-label="Close"><X size={14} /></button>
      </header>
      <p className="muted small"><Info size={12} /> Edits for clarity, rhythm and specificity, in your voice. Every claim, number and citation stays as written. This is a style editor: it does not promise how any AI-detector will score the text, and venues that ask for disclosure of AI assistance still expect it (see Publish).</p>

      {busy === 'analyze' && !analysis && <p className="muted"><Loader2 size={13} className="spin" /> Reading…</p>}
      {analysis && (
        <div className="rl-voice-grid">
          <div className={`rl-score ${tone(analysis.score)}`}>
            <strong>{analysis.score ?? '—'}</strong><small>{analysis.label || 'style score'}</small>
          </div>
          <div className="grow">
            {analysis.note && analysis.score == null && <p className="muted">{analysis.note}</p>}
            <dl className="rl-metrics">
              {Object.entries(analysis.metrics || {}).map(([k, v]) => <div key={k}><dt>{METRIC_LABELS[k]?.[0] || k}</dt><dd>{v}{METRIC_LABELS[k]?.[1] ? <small> {METRIC_LABELS[k][1]}</small> : null}</dd></div>)}
            </dl>
          </div>
        </div>
      )}
      {analysis?.issues?.length > 0 && (
        <ul className="rl-issues">
          {analysis.issues.slice(0, 8).map((i, n) => <li key={n}><span className="tag tag-default">{i.kind}</span> <q>{i.text}</q> <small>→ {i.suggestion}</small></li>)}
          {analysis.issues.length > 8 && <li className="muted small">+ {analysis.issues.length - 8} more</li>}
        </ul>
      )}
      {analysis && analysis.score != null && analysis.issues.length === 0 && <p className="ok-line"><Check size={13} /> No stock phrasing or rhythm problems found.</p>}

      <div className="rl-voice-actions">
        <Segmented size="sm" value={level} onChange={setLevel} label="Edit strength" options={[{ value: 'light', label: 'Light' }, { value: 'standard', label: 'Standard' }, { value: 'deep', label: 'Deep' }]} />
        <input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={400} placeholder="Your voice (optional): “first person plural, British spelling, short sentences”" aria-label="Voice notes" />
        <button className="primary-button small" onClick={polish} disabled={!!busy || !text.trim() || !saved}>{busy === 'polish' ? <Loader2 size={13} className="spin" /> : <Wand2 size={13} />} Edit for natural voice</button>
      </div>

      {edit && (
        <div className="rl-edit">
          <div className="results-head">
            <strong>{edit.changed ? `Proposed edit (${edit.engine === 'ai' ? 'AI' : 'rule-based'})` : 'Nothing to change'}</strong>
            {edit.before.score != null && edit.after.score != null && <span className="muted small">Style score {edit.before.score} → {edit.after.score}</span>}
          </div>
          {edit.changed ? (
            <>
              <div className="rl-compare"><div><small>BEFORE</small><p>{text}</p></div><div><small>AFTER</small><p>{edit.text}</p></div></div>
              <div className="modal-actions"><button className="secondary-button small" onClick={() => setEdit(null)}>Discard</button><button className="primary-button small" onClick={apply}><Check size={13} /> Apply edit</button></div>
            </>
          ) : <p className="muted">The text already reads naturally at this strength. Try Deep, or edit by hand.</p>}
        </div>
      )}
    </section>
  );
}
