// ─── Ask library: one question to every book, answered with its sources ───────
import React, { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { BookmarkPlus, Check, Copy, Library, MessageCircleQuestion, Send, Square, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';
import { useQuery } from '../hooks/useAsync';
import { applyDelta } from '../lib/sse';
import { paragraphLink } from '../lib/jump';
import { EmptyState, ErrorState, Modal, RichText, Skeleton } from '../components/ui';

const conversations = new Map(); // account id -> turns, so the page keeps its conversation while you read a source

const place = (s) => [s.chapter_title, s.page && `page ${s.page}`].filter(Boolean).join(' · ');

function Sources({ turn, onOpen, marked }) {
  const [all, setAll] = useState(false);
  const cited = turn.sources.filter((s) => turn.cited?.includes(s.n));
  const shown = all || !cited.length ? turn.sources : cited;
  return (
    <section className="ask-sources" aria-label="Sources">
      <header>
        <strong>{cited.length ? `${cited.length} ${cited.length === 1 ? 'source' : 'sources'}` : 'Closest passages'}</strong>
        {cited.length > 0 && cited.length < turn.sources.length && (
          <button className="text-button" onClick={() => setAll((v) => !v)}>{all ? 'Only the cited ones' : `Show all ${turn.sources.length} passages found`}</button>
        )}
      </header>
      <ol>
        {shown.map((s) => (
          <li key={s.n}>
            <button id={`src-${turn.id}-${s.n}`} className={`ask-source ${marked === s.n ? 'marked' : ''}`} onClick={() => onOpen(s)}>
              <b>{s.n}</b>
              <span><strong>{s.document_title}</strong><small>{place(s)}</small><q>{s.text.length > 240 ? `${s.text.slice(0, 240).replace(/\s\S*$/, '')}…` : s.text}</q></span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Turn({ turn, onOpen, onSave }) {
  const [marked, setMarked] = useState(null);
  const point = (n) => {
    setMarked(n);
    document.getElementById(`src-${turn.id}-${n}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  };
  const cite = (n, key) => {
    const s = turn.sources?.find((x) => x.n === n);
    return s ? <button key={key} className="cite" onClick={() => (turn.done ? point(n) : undefined)} title={`${s.document_title} · ${place(s)}`} aria-label={`Source ${n}: ${s.document_title}`}>{n}</button> : null;
  };
  return (
    <article className="ask-turn">
      <h2>{turn.question}</h2>
      {turn.error ? <ErrorState error={turn.error} compact />
        : turn.answer ? <div className={`ask-answer ${turn.done ? '' : 'writing'}`}><RichText text={turn.answer} cite={cite} /></div>
          : !turn.stopped && <div className="ask-wait" role="status"><div className="typing-dots"><span /><span /><span /></div> {turn.sources ? `Reading ${turn.sources.length} passages…` : 'Searching your books…'}</div>}
      {turn.stopped && <p className="muted small">Stopped before the end.</p>}
      {turn.notes?.map((n) => <p key={n} className="muted small">{n}</p>)}
      {turn.done && turn.engine === 'local' && <p className="muted small">Quoted word for word from your books. No AI model was available to write an answer.</p>}
      {turn.done && turn.sources?.length > 0 && <Sources turn={turn} onOpen={onOpen} marked={marked} />}
      {turn.done && turn.found && (
        <div className="ask-actions">
          <button className="text-button" onClick={() => navigator.clipboard?.writeText(turn.answer)}><Copy size={13} /> Copy</button>
          <button className="text-button" onClick={() => onSave(turn)}><BookmarkPlus size={13} /> Save to notebook</button>
        </div>
      )}
    </article>
  );
}

function BookPicker({ open, onClose, books, value, onChange }) {
  const [filter, setFilter] = useState('');
  const toggle = (id) => onChange(value.includes(id) ? value.filter((x) => x !== id) : [...value, id]);
  return (
    <Modal open={open} onClose={onClose} title="Which books?" size="sm" footer={<>
      <button className="secondary-button" onClick={() => onChange([])} disabled={!value.length}>All books</button>
      <button className="primary-button" onClick={onClose}>Done</button></>}>
      <input className="input" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by title" aria-label="Filter books" />
      <div className="ask-books">
        {books.filter((b) => b.title.toLowerCase().includes(filter.toLowerCase())).map((b) => (
          <button key={b.id} role="checkbox" aria-checked={value.includes(b.id)} className={value.includes(b.id) ? 'on' : ''} onClick={() => toggle(b.id)}>
            <i>{value.includes(b.id) && <Check size={12} />}</i><span>{b.title}<small>{b.author}</small></span>
          </button>
        ))}
      </div>
    </Modal>
  );
}

export default function AskPage() {
  const { user, prefs, notify, setUploadOpen, confirm } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const docs = useQuery(() => api.documents.list({ sort: 'recent' }), []);
  const books = (docs.data || []).filter((d) => d.status === 'ready');
  const [turns, setTurns] = useState(() => conversations.get(user?.id) || []);
  const [input, setInput] = useState('');
  const [scope, setScope] = useState([]);
  const [picking, setPicking] = useState(false);
  const request = useRef(null);
  const endRef = useRef(null);
  const busy = turns.length > 0 && !turns[turns.length - 1].done;

  useEffect(() => { conversations.set(user?.id, turns.filter((t) => t.done)); }, [turns, user?.id]);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => { if (busy) endRef.current?.scrollIntoView({ block: 'end' }); }, [turns, busy]);

  const ask = async (text) => {
    const question = text.trim();
    if (question.length < 2 || busy) return;
    setInput('');
    const id = Date.now().toString(36);
    const update = (patch) => setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...patch } : t)));
    const history = turns.filter((t) => t.found).slice(-3).flatMap((t) => [{ role: 'user', content: t.question }, { role: 'assistant', content: t.answer }]);
    setTurns((all) => [...all, { id, question, answer: '' }]);
    const ctrl = new AbortController();
    request.current = ctrl;
    let answer = '';
    const language = prefs.languages?.ai;
    try {
      const done = await api.library.ask({ question, document_ids: scope, history, reply_language: language && language !== 'auto' ? language : undefined }, (event) => {
        if (event.type === 'sources') update({ sources: event.sources, notes: event.notes });
        if (event.type === 'delta' || event.type === 'reset') { answer = applyDelta(answer, event); update({ answer }); }
      }, ctrl.signal);
      update({ answer: done.answer, cited: done.cited, engine: done.engine, found: done.found, done: true });
    } catch (error) {
      if (error.name === 'AbortError') update({ done: true, stopped: true });
      else update({ done: true, error });
    }
  };

  // a question handed over by the search window; the history entry is cleaned so Back does not ask it again
  const asked = useRef(false);
  useEffect(() => {
    const q = location.state?.question;
    if (!q || asked.current) return;
    asked.current = true;
    navigate('/ask', { replace: true, state: null });
    ask(q);
  }, [location.state]); // eslint-disable-line

  const save = async (turn) => {
    const list = turn.sources.filter((s) => turn.cited.includes(s.n)).map((s) => `[${s.n}] ${s.document_title}, ${place(s)}`).join('\n');
    try {
      await api.notes.create({ title: turn.question.slice(0, 160), content: `${turn.answer}\n\n${list}`, category: 'AI Insight', note_type: 'ai_insight' });
      notify('Saved to your notebook', 'success', { action: { label: 'Open', onClick: () => navigate('/notes') } });
    } catch (err) { notify(err.message, 'error'); }
  };
  const clear = async () => { if (await confirm({ title: 'Clear this conversation?', confirmLabel: 'Clear' })) setTurns([]); };

  const examples = books.slice(0, 3).map((b) => `What is the main idea of ${b.title}?`);
  const scopeLabel = !scope.length ? `All ${books.length} books` : scope.length === 1 ? books.find((b) => b.id === scope[0])?.title || '1 book' : `${scope.length} books`;
  return (
    <div className="page-shell ask-page">
      <header className="topbar">
        <div><div className="eyebrow">ASK LIBRARY</div><h1>One question, all your books.</h1></div>
        {turns.length > 0 && <div className="top-actions"><button className="secondary-button" onClick={clear} disabled={busy}><Trash2 size={14} /> Clear</button></div>}
      </header>
      {docs.loading && !docs.data ? <Skeleton h={220} />
        : docs.error && !docs.data ? <ErrorState error={docs.error} onRetry={docs.reload} />
          : !books.length ? <EmptyState icon={MessageCircleQuestion} title="No books to ask yet." description="Add a book and you can ask it anything." action="Add a book" onAction={() => setUploadOpen(true)} />
            : <>
              <div className="ask-turns">
                {!turns.length && (
                  <div className="ask-intro">
                    <p>Answers come only from your own books. Every statement carries a number that opens the exact paragraph it came from. You can ask in Tamil or English, whatever language the book is in.</p>
                    <div className="ask-examples">{examples.map((q) => <button key={q} className="prompt-chip" onClick={() => ask(q)}>{q}</button>)}</div>
                  </div>
                )}
                {turns.map((t) => <Turn key={t.id} turn={t} onOpen={(s) => navigate(paragraphLink(s))} onSave={save} />)}
                <div ref={endRef} className="ask-end" />
              </div>
              <form className="ask-form" onSubmit={(e) => { e.preventDefault(); ask(input); }}>
                <textarea rows={1} value={input} maxLength={1000} onChange={(e) => setInput(e.target.value)} placeholder="Ask your books anything…" aria-label="Your question"
                  onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(input); } }} />
                <button type="button" className="ask-scope" onClick={() => setPicking(true)}><Library size={13} /> <span>{scopeLabel}</span></button>
                {busy ? <button type="button" className="primary-button ask-send" onClick={() => request.current?.abort()} aria-label="Stop writing"><Square size={14} /></button>
                  : <button className="primary-button ask-send" disabled={input.trim().length < 2} aria-label="Ask"><Send size={15} /></button>}
              </form>
              <BookPicker open={picking} onClose={() => setPicking(false)} books={books} value={scope} onChange={setScope} />
            </>}
    </div>
  );
}
