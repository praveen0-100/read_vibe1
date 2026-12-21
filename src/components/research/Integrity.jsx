// ─── Integrity: plagiarism screening with highlighted passages, source matches and rewrite help ──────────────
import React, { useMemo, useState } from 'react';
import { AlertTriangle, Check, ExternalLink, Globe, Info, Library, Loader2, Quote, RefreshCw, ShieldCheck, Wand2 } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';

const LEVELS = {
  verbatim: { label: 'Copied wording', hint: 'Matches a source word for word' },
  near: { label: 'Very close', hint: 'Long runs of identical words' },
  paraphrase: { label: 'Close paraphrase', hint: 'Same ideas and key words as a source sentence' },
};
const RISK = { low: 'Low similarity', moderate: 'Moderate similarity', high: 'High similarity' };

function Gauge({ value, risk }) {
  return (
    <div className={`rl-gauge ${risk}`} role="img" aria-label={`${value}% similarity`} style={{ '--p': Math.min(100, value * 2.5) }}>
      <div><strong>{value}%</strong><small>similar</small></div>
    </div>
  );
}

function Segment({ seg, active, onPick }) {
  if (!seg.level) return <span className="pg-seg">{seg.text} </span>;
  const cls = `pg-seg flagged ${seg.level} ${seg.attributed ? 'att' : ''} ${seg.quoted ? 'quo' : ''} ${active ? 'active' : ''}`;
  return <button className={cls} onClick={onPick} title={`${LEVELS[seg.level].label}${seg.quoted ? ' · quoted' : seg.attributed ? ' · cited' : ''}`}>{seg.text} </button>;
}

function Detail({ seg, project, report, onClose }) {
  const { notify } = useApp();
  const [fix, setFix] = useState(null);
  const [busy, setBusy] = useState(false);
  const suggest = async () => {
    setBusy(true);
    try { setFix(await api.research.integrityRewrite(project.id, seg.text, seg.match)); } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };
  const src = report.sources[seg.source];
  return (
    <aside className="rl-detail-pane" aria-live="polite">
      <div className="results-head"><strong>{LEVELS[seg.level].label}</strong><button className="text-button" onClick={onClose}>Close</button></div>
      <p className="muted small">{LEVELS[seg.level].hint}{seg.run ? ` · longest identical run: ${seg.run} words` : ''}{seg.attributed ? ' · this sentence has a citation, so it is not counted as risk' : ''}{seg.quoted ? ' · inside quotation marks, not counted as risk' : ''}</p>
      <div className="rl-compare">
        <div><small>YOUR TEXT</small><p>{seg.text}</p></div>
        <div><small>{src?.label?.toUpperCase()} {src?.url && <a href={src.url} target="_blank" rel="noreferrer noopener"><ExternalLink size={10} /></a>}</small><p>{seg.match || '—'}</p></div>
      </div>
      {!fix && <button className="secondary-button small" onClick={suggest} disabled={busy}>{busy ? <Loader2 size={13} className="spin" /> : <Wand2 size={13} />} Help me reword it</button>}
      {fix && (
        <div className="rl-fix">
          {fix.suggestions.map((s, i) => (
            <div key={i}><small>{s.engine === 'ai' ? 'AI SUGGESTION' : 'STARTING POINT'}</small><p>{s.text}</p><button className="text-button" onClick={() => navigator.clipboard?.writeText(s.text).then(() => notify('Copied'))}>Copy</button></div>
          ))}
          <ul>{fix.advice.map((a) => <li key={a}>{a}</li>)}</ul>
        </div>
      )}
    </aside>
  );
}

export default function Integrity({ project, onUpdate, goDraft }) {
  const { notify } = useApp();
  const [opts, setOpts] = useState({ online: false, include_library: false, include_pages: true });
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState(null);
  const last = project.workspace?.integrity || [];
  const drafted = Object.values(project.sections || {}).some((s) => s.content?.trim());

  const run = async () => {
    setBusy(true); setPicked(null);
    try {
      const out = await api.research.integrityCheck(project.id, opts);
      setReport(out);
      const s = out.summary;
      onUpdate({ workspace: { ...project.workspace, last_integrity: s, integrity: [...last, { ...s }].slice(-6) } });
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };

  const grouped = useMemo(() => (report?.sections || []).map((sec) => {
    const paras = [];
    sec.segments.forEach((seg, i) => { (paras[seg.p] ||= []).push({ ...seg, id: `${sec.key}-${i}` }); });
    return { ...sec, paras: paras.filter(Boolean) };
  }), [report]);
  const s = report?.summary;

  return (
    <div className="rl-integrity">
      <div className="rl-intro">
        <ShieldCheck size={18} />
        <p>Screens your draft against your references, uploaded sources, captured web pages{opts.include_library ? ', your library' : ''}{opts.online ? ', scholarly records and Wikipedia' : ''}, and against your own other sections. Quoted and cited passages are shown but not counted as risk.</p>
      </div>
      <div className="rl-options">
        <label className="check-line"><input type="checkbox" checked={opts.include_pages} onChange={(e) => setOpts({ ...opts, include_pages: e.target.checked })} /> <Globe size={13} /> Captured web pages</label>
        <label className="check-line"><input type="checkbox" checked={opts.include_library} onChange={(e) => setOpts({ ...opts, include_library: e.target.checked })} /> <Library size={13} /> My library</label>
        <label className="check-line"><input type="checkbox" checked={opts.online} onChange={(e) => setOpts({ ...opts, online: e.target.checked })} /> <Globe size={13} /> Look up key sentences online (OpenAlex, Wikipedia)</label>
        <span className="grow" />
        <button className="primary-button" onClick={run} disabled={busy || !drafted}>{busy ? <Loader2 size={14} className="spin" /> : report ? <RefreshCw size={14} /> : <ShieldCheck size={14} />} {report ? 'Re-run check' : 'Run plagiarism check'}</button>
      </div>
      {!drafted && <p className="warning-line"><AlertTriangle size={13} /> Write or generate at least one section first.</p>}

      {!report && last.length > 0 && (
        <p className="muted small">Last check: {last[last.length - 1].similarity}% similarity on {new Date(last[last.length - 1].checked_at).toLocaleDateString()}. History: {last.map((h) => `${h.similarity}%`).join(' → ')}</p>
      )}

      {report && (
        <>
          <div className="rl-summary-card">
            <Gauge value={s.similarity} risk={s.risk} />
            <div className="grow">
              <h3>{RISK[s.risk]}</h3>
              <p className="muted">{s.originality}% of {s.words.toLocaleString()} words show no overlap with the {s.sources_checked} sources checked.</p>
              <div className="rl-stats">
                <span className="verbatim">{s.verbatim} words copied</span>
                <span className="near">{s.near} very close</span>
                <span className="paraphrase">{s.paraphrase} paraphrased</span>
                <span className="att"><Quote size={11} /> {s.attributed}% cited</span>
                <span className="quo">{s.quoted}% quoted</span>
              </div>
              {report.online?.note && <p className="muted small"><Info size={12} /> {report.online.note}</p>}
              {opts.online && report.online?.queried > 0 && <p className="muted small"><Info size={12} /> Looked up {report.online.queried} sentences online; {report.online.found} extra source{report.online.found === 1 ? '' : 's'} compared.</p>}
            </div>
          </div>
          <p className="muted small"><Info size={12} /> {report.disclaimer}</p>

          <div className="rl-legend"><span className="verbatim">Copied wording</span><span className="near">Very close</span><span className="paraphrase">Close paraphrase</span><span className="att">Dotted: cited</span><span className="quo">Dashed: quoted</span></div>
          <div className={`rl-report ${picked ? 'with-pane' : ''}`}>
            <div className="rl-docs">
              {grouped.map((sec) => (
                <section key={sec.key} className="rl-doc">
                  <div className="results-head"><strong>{sec.title}</strong><span className={`rl-pill ${sec.similarity >= 20 ? 'high' : sec.similarity >= 8 ? 'moderate' : 'low'}`}>{sec.similarity}%</span><button className="text-button" onClick={() => goDraft(sec.key)}>Edit →</button></div>
                  {sec.paras.map((para, i) => (
                    <p key={i} className="rl-para">{para.map((seg) => <Segment key={seg.id} seg={seg} active={picked?.id === seg.id} onPick={() => setPicked(seg)} />)}</p>
                  ))}
                </section>
              ))}
            </div>
            {picked && <Detail key={picked.id} seg={picked} project={project} report={report} onClose={() => setPicked(null)} />}
          </div>

          <section className="rl-panel">
            <h3>Sources compared</h3>
            <ul className="rl-sources">
              {report.sources.map((src) => (
                <li key={src.index} className={src.matches ? 'hit' : ''}>
                  <span className="tag tag-default">{src.kind}</span>
                  <span className="grow">{src.url ? <a href={src.url} target="_blank" rel="noreferrer noopener">{src.label}</a> : src.label}</span>
                  {src.matches > 0 ? <strong>{src.share}% · {src.matches} passage{src.matches > 1 ? 's' : ''}</strong> : <small className="muted"><Check size={11} /> no overlap</small>}
                </li>
              ))}
            </ul>
          </section>
          {report.self_overlap.length > 0 && (
            <section className="rl-panel">
              <h3>Repeated inside your own paper</h3>
              <ul className="rl-list">{report.self_overlap.map((o, i) => <li key={i}><span>“{o.sentence}” <small className="muted">· {o.title} repeats {o.also_in}</small></span></li>)}</ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
