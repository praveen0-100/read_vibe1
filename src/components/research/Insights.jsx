// ─── Insights: literature matrix, technology landscape and gaps across every collected source ───────────────
import React from 'react';
import { AlertTriangle, Cpu, FlaskConical, Layers, RefreshCw } from 'lucide-react';
import { api } from '../../api/client';
import { useQuery } from '../../hooks/useAsync';
import { EmptyState, ErrorState, Spinner } from '../ui';

function Landscape({ title, items, icon: Icon, tone }) {
  if (!items?.length) return null;
  const max = Math.max(...items.map((i) => new Set(i.sources).size));
  return (
    <section className="rl-panel">
      <h3><Icon size={14} /> {title}</h3>
      <ul className="rl-bars">
        {items.slice(0, 10).map((it) => {
          const n = new Set(it.sources).size;
          return (
            <li key={it.name} title={[...new Set(it.sources)].join('\n')}>
              <span>{it.name}</span>
              <div className="bar"><i className={tone} style={{ width: `${Math.max(8, (n / max) * 100)}%` }} /></div>
              <small>{n} source{n === 1 ? '' : 's'}</small>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export default function Insights({ project, goStep }) {
  const q = useQuery(() => api.research.insights(project.id), [project.id, project.references.length, project.workspace?.pages, JSON.stringify(project.references.map((r) => r.included))]);
  if (q.error) return <ErrorState error={q.error} onRetry={q.reload} />;
  if (!q.data) return <div className="ai-loading"><Spinner /> <span>Reading your sources…</span></div>;
  const d = q.data;
  if (!d.sources) return <EmptyState icon={Layers} title="No sources to compare yet" description="Add references with abstracts or capture web pages, and this page maps their methods, technologies and gaps." action="Add sources" onAction={() => goStep('sources')} />;
  return (
    <div className="rl-insights">
      <div className="results-head">
        <span>{d.sources} sources compared{d.year_range ? ` · ${d.year_range[0]}–${d.year_range[1]}` : ''}</span>
        <button className="secondary-button small" onClick={q.reload}><RefreshCw size={13} /> Refresh</button>
      </div>

      {d.unexplored?.length > 0 && (
        <section className="rl-panel accent">
          <h3><AlertTriangle size={14} /> Possible gaps: concepts no source studies together</h3>
          <ul className="rl-list">{d.unexplored.map((u) => <li key={u.a + u.b}><span><strong>{u.a}</strong> × <strong>{u.b}</strong></span></li>)}</ul>
        </section>
      )}

      <div className="rl-grid">
        <Landscape title="Technologies" icon={Cpu} items={d.technologies} tone="blue" />
        <Landscape title="Methods" icon={FlaskConical} items={d.methods} tone="green" />
        <Landscape title="Datasets" icon={Layers} items={d.datasets} tone="amber" />
        <Landscape title="Metrics" icon={Layers} items={d.metrics} tone="purple" />
      </div>

      {d.recurring_ideas?.length > 0 && (
        <section className="rl-panel">
          <h3>Ideas that recur across sources</h3>
          <div className="rl-chips">{d.recurring_ideas.map((r) => <span key={r.idea} className="tag tag-default">{r.idea} · {r.sources}</span>)}</div>
        </section>
      )}

      <section className="rl-panel">
        <h3>Literature matrix</h3>
        <div className="rl-table-wrap">
          <table className="rl-table">
            <thead><tr><th>Source</th><th>Contribution</th><th>Methods</th><th>Technologies</th><th>Key finding</th><th>Limitation</th></tr></thead>
            <tbody>
              {d.matrix.map((m) => (
                <tr key={m.id}>
                  <td><strong>{m.title}</strong><small>{m.authors.slice(0, 2).join(', ')}{m.year ? ` · ${m.year}` : ''}{m.kind === 'web' ? ' · web' : ''}</small></td>
                  <td>{m.contribution || '—'}</td>
                  <td>{m.methods.join(', ') || '—'}</td>
                  <td>{m.technologies.join(', ') || '—'}</td>
                  <td>{m.finding || '—'}</td>
                  <td>{m.limitation || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {d.limitations?.length > 0 && (
        <section className="rl-panel">
          <h3><AlertTriangle size={14} /> Limitations the authors state</h3>
          <ul className="rl-list">{d.limitations.map((l, i) => <li key={i}><span>{l.text} <small className="muted">· {l.source}</small></span></li>)}</ul>
        </section>
      )}
      <p className="muted small">Everything here is quoted or counted from your sources&apos; text. Abstracts are short, so read the full paper before relying on a row.</p>
    </div>
  );
}
