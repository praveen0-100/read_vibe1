// ─── Web capture: pull articles, core ideas, technologies and methods from the web into a project ───────────
import React, { useState } from 'react';
import {
  AlertTriangle, BookmarkPlus, ChevronDown, ChevronUp, ClipboardPaste, Cpu, ExternalLink, FlaskConical, Globe, Info, Link2, Loader2, Search,
  Sparkles, Trash2,
} from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { useQuery } from '../../hooks/useAsync';
import { Segmented, Spinner } from '../ui';

function Bullets({ title, items, icon: Icon }) {
  if (!items?.length) return null;
  return (
    <div className="rl-block">
      <h4>{Icon && <Icon size={12} />} {title}</h4>
      <ul>{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </div>
  );
}

function Chips({ title, items, tone = 'default' }) {
  if (!items?.length) return null;
  return (
    <div className="rl-block">
      <h4>{title}</h4>
      <div className="rl-chips">{items.map((t) => <span key={t.name || t} className={`tag tag-${tone}`}>{t.name || t}{t.count > 1 ? ` ×${t.count}` : ''}</span>)}</div>
    </div>
  );
}

function PageCard({ page, onPromote, onRemove, busy }) {
  const [open, setOpen] = useState(false);
  const a = page.analysis || {};
  return (
    <article className="rl-card">
      <header>
        <div className="grow">
          <strong>{page.title}</strong>
          <small>
            {page.site}{page.authors?.length ? ` · ${page.authors.slice(0, 2).join(', ')}${page.authors.length > 2 ? ' et al.' : ''}` : ''}{page.year ? ` · ${page.year}` : ''} · {page.words.toLocaleString()} words · {a.reading_minutes || 1} min read
          </small>
        </div>
        {page.url && <a className="icon-ghost sm" href={page.url} target="_blank" rel="noreferrer noopener" aria-label="Open original"><ExternalLink size={13} /></a>}
      </header>
      {a.summary && <p className="rl-summary">{a.summary}</p>}
      <div className="rl-chips">
        {(a.technologies || []).slice(0, 5).map((t) => <span key={t.name} className="tag tag-blue"><Cpu size={10} /> {t.name}</span>)}
        {(a.methods || []).slice(0, 3).map((t) => <span key={t.name} className="tag tag-green"><FlaskConical size={10} /> {t.name}</span>)}
        {(a.datasets || []).slice(0, 2).map((t) => <span key={t} className="tag tag-default">{t}</span>)}
      </div>
      {open && (
        <div className="rl-detail">
          <Bullets title="Core ideas" items={a.core_ideas} icon={Sparkles} />
          <Bullets title="Contributions" items={a.contributions} />
          <Chips title="Technologies & tools" items={a.technologies} tone="blue" />
          <Chips title="Methods" items={a.methods} tone="green" />
          <Chips title="Datasets" items={a.datasets} />
          <Chips title="Metrics" items={a.metrics} />
          <Chips title="Named techniques" items={a.named_techniques} />
          <Bullets title="Findings" items={a.findings} />
          <Bullets title="Limitations & open questions" items={a.limitations} icon={AlertTriangle} />
          <Chips title="Key phrases" items={a.key_phrases} />
        </div>
      )}
      <footer>
        <button className="text-button" onClick={() => setOpen((o) => !o)}>{open ? <><ChevronUp size={13} /> Hide analysis</> : <><ChevronDown size={13} /> Show analysis</>}</button>
        <span className="grow" />
        {page.reference_id
          ? <span className="added-pill">In references</span>
          : <button className="secondary-button small" disabled={busy} onClick={onPromote}><BookmarkPlus size={13} /> Use as reference</button>}
        <button className="icon-ghost sm" onClick={onRemove} aria-label="Remove page"><Trash2 size={13} /></button>
      </footer>
    </article>
  );
}

export default function WebCapture({ project, onUpdate }) {
  const { notify, confirm } = useApp();
  const pages = useQuery(() => api.research.webPages(project.id), [project.id, project.workspace?.pages]);
  const [mode, setMode] = useState('urls');
  const [urls, setUrls] = useState('');
  const [paste, setPaste] = useState({ title: '', text: '' });
  const [doi, setDoi] = useState('');
  const [query, setQuery] = useState(project.topic.slice(0, 120));
  const [found, setFound] = useState(null);
  const [picked, setPicked] = useState(new Set());
  const [busy, setBusy] = useState(null);
  const [errors, setErrors] = useState([]);

  const refresh = (extra = {}) => { onUpdate({ workspace: { ...project.workspace, ...extra } }); pages.reload(); };

  const ingest = async (payload) => {
    setBusy('ingest'); setErrors([]);
    try {
      const out = await api.research.webIngest(project.id, payload);
      setErrors(out.errors || []);
      if (out.added.length) {
        notify(`${out.added.length} page${out.added.length > 1 ? 's' : ''} captured and analysed`, 'success');
        refresh({ pages: out.total });
        setUrls(''); setPaste({ title: '', text: '' }); setPicked(new Set());
        setFound((f) => f && { ...f, results: f.results.map((r) => (payload.urls?.includes(r.url) ? { ...r, captured: true } : r)) });
      } else if (!out.errors?.length) notify('Nothing new was captured', 'info');
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };

  const search = async (e) => {
    e.preventDefault();
    setBusy('search'); setFound(null);
    try { setFound(await api.research.webSearch(project.id, query, 8)); } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };

  const byDoi = async (e) => {
    e.preventDefault();
    setBusy('doi');
    try {
      const out = await api.research.addByDoi(project.id, doi);
      onUpdate(out.project); setDoi('');
      notify(`Added “${out.reference.title.slice(0, 60)}”`, 'success');
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };

  const promote = async (pg) => {
    setBusy(pg.id);
    try { const out = await api.research.webPromote(project.id, pg.id); onUpdate(out.project); pages.reload(); notify(out.already ? 'Already in your references' : 'Added to your references', out.already ? 'info' : 'success'); }
    catch (err) { notify(err.message, 'error'); } finally { setBusy(null); }
  };
  const remove = async (pg) => {
    if (!(await confirm({ title: 'Remove this captured page?', message: pg.title, confirmLabel: 'Remove', danger: true }))) return;
    try { await api.research.webRemove(project.id, pg.id); refresh({ pages: Math.max(0, (project.workspace?.pages || 1) - 1) }); } catch (err) { notify(err.message, 'error'); }
  };

  const list = pages.data?.pages || [];
  return (
    <div className="rl-capture">
      <div className="rl-intro">
        <Globe size={18} />
        <p>Capture articles, preprints and PDFs from the web. ReadVibe pulls out the text, then lists the <strong>core ideas</strong>, <strong>technologies</strong>, <strong>methods</strong>, datasets and limitations, quoted from the page. Captured pages ground your draft and are checked by the plagiarism screen.</p>
      </div>

      <Segmented size="sm" value={mode} onChange={setMode} label="Capture method"
        options={[{ value: 'urls', label: 'Web addresses' }, { value: 'search', label: 'Search the web' }, { value: 'paste', label: 'Paste text' }, { value: 'doi', label: 'Add by DOI' }]} />

      {mode === 'urls' && (
        <form className="rl-form" onSubmit={(e) => { e.preventDefault(); ingest({ urls: urls.split(/\s+/).filter(Boolean) }); }}>
          <textarea className="input" rows={3} value={urls} onChange={(e) => setUrls(e.target.value)} placeholder={'One address per line (up to 8)\nhttps://arxiv.org/abs/…  ·  https://example.org/paper.pdf'} aria-label="Web addresses" />
          <button className="primary-button" disabled={busy || !urls.trim()}>{busy === 'ingest' ? <Loader2 size={14} className="spin" /> : <Link2 size={14} />} Capture &amp; analyse</button>
        </form>
      )}
      {mode === 'paste' && (
        <form className="rl-form" onSubmit={(e) => { e.preventDefault(); ingest({ text: paste.text, title: paste.title }); }}>
          <input className="input" value={paste.title} onChange={(e) => setPaste({ ...paste, title: e.target.value })} placeholder="Title (optional)" aria-label="Title" />
          <textarea className="input" rows={6} value={paste.text} onChange={(e) => setPaste({ ...paste, text: e.target.value })} placeholder="Paste the text of a paper you can read but ReadVibe cannot reach (paywalled, behind a login)…" aria-label="Pasted text" />
          <button className="primary-button" disabled={busy || paste.text.trim().split(/\s+/).length < 25}>{busy === 'ingest' ? <Loader2 size={14} className="spin" /> : <ClipboardPaste size={14} />} Analyse text</button>
        </form>
      )}
      {mode === 'doi' && (
        <form className="rl-form row" onSubmit={byDoi}>
          <input className="input" value={doi} onChange={(e) => setDoi(e.target.value)} placeholder="10.1000/xyz123 or https://doi.org/…" aria-label="DOI" />
          <button className="primary-button" disabled={busy || doi.trim().length < 7}>{busy === 'doi' ? <Loader2 size={14} className="spin" /> : <BookmarkPlus size={14} />} Add reference</button>
        </form>
      )}
      {mode === 'search' && (
        <>
          <form className="rl-form row" onSubmit={search}>
            <input className="input" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Web search" />
            <button className="primary-button" disabled={busy || query.trim().length < 2}>{busy === 'search' ? <Loader2 size={14} className="spin" /> : <Search size={14} />} Search</button>
          </form>
          {busy === 'search' && <div className="ai-loading"><Spinner /> <span>Searching arXiv and the web…</span></div>}
          {found?.warnings?.map((w) => <p key={w} className="warning-line"><Info size={13} /> {w}</p>)}
          {found && !found.results.length && !found.warnings?.length && <p className="muted">Nothing found. Try different words.</p>}
          {found?.results?.length > 0 && (
            <>
              <div className="results-head"><span>{found.results.length} results</span>
                {picked.size > 0 && <button className="primary-button small" disabled={busy} onClick={() => ingest({ urls: [...picked].slice(0, 8) })}><Link2 size={13} /> Capture {Math.min(picked.size, 8)} selected</button>}
              </div>
              <ul className="rl-results">
                {found.results.map((r) => (
                  <li key={r.url} className={r.captured ? 'done' : ''}>
                    <input type="checkbox" disabled={r.captured} checked={picked.has(r.url) || r.captured} aria-label={`Select ${r.title}`}
                      onChange={() => setPicked((s) => { const n = new Set(s); n.has(r.url) ? n.delete(r.url) : n.add(r.url); return n; })} />
                    <div><strong>{r.title}</strong><small>{r.source}{r.year ? ` · ${r.year}` : ''} · {new URL(r.url).hostname.replace('www.', '')}</small>{r.snippet && <p>{r.snippet}</p>}</div>
                    <a className="icon-ghost sm" href={r.url} target="_blank" rel="noreferrer noopener" aria-label="Open"><ExternalLink size={13} /></a>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}

      {errors.map((e, i) => <p key={i} className="warning-line"><AlertTriangle size={13} /> <span><strong>{e.url}</strong>: {e.error}</span></p>)}

      <div className="section-heading">
        <div><div className="eyebrow">CAPTURED PAGES</div><h2>{list.length} page{list.length === 1 ? '' : 's'}</h2></div>
      </div>
      {pages.error && <p className="warning-line"><AlertTriangle size={13} /> Could not load captured pages.</p>}
      {!list.length && !pages.error && <p className="muted">Pages you capture appear here with their extracted ideas, technologies and methods.</p>}
      <div className="rl-cards">
        {list.map((pg) => <PageCard key={pg.id} page={pg} busy={busy === pg.id} onPromote={() => promote(pg)} onRemove={() => remove(pg)} />)}
      </div>
    </div>
  );
}
