// Study → Quizzes: quizzes the AI writes from a book, you reword with a prompt, or you write and edit by hand.
import React, { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowLeft, ArrowUp, Check, ListChecks, Loader2, Pencil, Play, Plus, Save, Sparkles, Trash2, Wand2, X } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { useQuery } from '../../hooks/useAsync';
import { EmptyState, Field, Modal, Segmented, Skeleton } from '../ui';
import QuizRunner from './QuizRunner';

const TYPE_LABEL = { multiple_choice: 'Multiple choice', true_false: 'True / false', short_answer: 'Short answer' };
const SUGGESTIONS = ['Make it harder', 'Add 3 more questions', 'Add 2 true/false questions', 'Simplify the wording', 'Remove question 1', 'Shuffle the order'];

const blankQuestion = (type = 'multiple_choice') => ({
  id: Math.random().toString(36).slice(2), type, question: '', explanation: '', answer: '',
  options: type === 'true_false' ? ['True', 'False'] : type === 'short_answer' ? [] : ['', '', '', ''], correct: type === 'short_answer' ? -1 : 0,
});

function QuestionEditor({ q, index, total, onChange, onMove, onRemove }) {
  const setType = (type) => onChange({ ...blankQuestion(type), id: q.id, question: q.question, explanation: q.explanation, answer: q.answer });
  const setOpt = (i, v) => onChange({ ...q, options: q.options.map((o, k) => (k === i ? v : o)) });
  const removeOpt = (i) => onChange({ ...q, options: q.options.filter((_, k) => k !== i), correct: q.correct === i ? 0 : q.correct > i ? q.correct - 1 : q.correct });
  return (
    <section className="qe-card">
      <header>
        <b>Question {index + 1}</b>
        <select className="input sm" value={q.type} onChange={(e) => setType(e.target.value)} aria-label="Question type">
          {Object.entries(TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <span className="grow" />
        <button className="icon-ghost sm" onClick={() => onMove(-1)} disabled={index === 0} aria-label="Move up"><ArrowUp size={14} /></button>
        <button className="icon-ghost sm" onClick={() => onMove(1)} disabled={index === total - 1} aria-label="Move down"><ArrowDown size={14} /></button>
        <button className="icon-ghost sm q-delete" onClick={onRemove} aria-label={`Delete question ${index + 1}`}><Trash2 size={14} /></button>
      </header>
      <textarea className="input" rows={2} placeholder="Write the question…" value={q.question} onChange={(e) => onChange({ ...q, question: e.target.value })} />
      {q.type === 'short_answer' ? (
        <textarea className="input" rows={2} placeholder="Model answer (used to mark the learner’s answer)" value={q.answer} onChange={(e) => onChange({ ...q, answer: e.target.value })} />
      ) : (
        <div className="qe-options" role="radiogroup" aria-label="Options — choose the correct one">
          {q.options.map((o, i) => (
            <div key={i} className={`qe-opt ${q.correct === i ? 'right' : ''}`}>
              <button type="button" role="radio" aria-checked={q.correct === i} className="qe-radio" onClick={() => onChange({ ...q, correct: i })} title="Mark as the correct answer">{q.correct === i && <Check size={12} />}</button>
              {q.type === 'true_false' ? <span>{o}</span> : <input className="input sm" value={o} placeholder={`Option ${String.fromCharCode(65 + i)}`} onChange={(e) => setOpt(i, e.target.value)} />}
              {q.type === 'multiple_choice' && q.options.length > 2 && <button className="icon-ghost sm" onClick={() => removeOpt(i)} aria-label="Remove option"><X size={13} /></button>}
            </div>
          ))}
          {q.type === 'multiple_choice' && q.options.length < 6 && <button className="text-button" onClick={() => onChange({ ...q, options: [...q.options, ''] })}><Plus size={12} /> Add option</button>}
        </div>
      )}
      <input className="input sm" placeholder="Explanation shown after answering (optional)" value={q.explanation} onChange={(e) => onChange({ ...q, explanation: e.target.value })} />
    </section>
  );
}

function Editor({ id, onBack, onPlay }) {
  const { notify } = useApp();
  const [quiz, setQuiz] = useState(null);
  const [draft, setDraft] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [busy, setBusy] = useState('');
  const loaded = useRef(false);

  useEffect(() => { api.quizzes.get(id).then((q) => { setQuiz(q); setDraft({ title: q.title, questions: q.questions }); loaded.current = true; }).catch((e) => notify(e.message, 'error')); }, [id]); // eslint-disable-line
  if (!draft) return <Skeleton h={240} />;
  const edit = (next) => { setDraft(next); setDirty(true); };
  const setQ = (i, q) => edit({ ...draft, questions: draft.questions.map((x, k) => (k === i ? q : x)) });
  const payload = () => ({ title: draft.title.trim() || 'Untitled quiz', questions: draft.questions.filter((q) => q.question.trim()) });

  const save = async () => {
    setBusy('save');
    try { const q = await api.quizzes.update(id, payload()); setQuiz(q); setDraft({ title: q.title, questions: q.questions }); setDirty(false); notify('Quiz saved', 'success'); return q; }
    catch (e) { notify(e.message, 'error'); return null; } finally { setBusy(''); }
  };
  const askAI = async (text = prompt) => {
    if (!text.trim()) return;
    setBusy('ai');
    try {
      if (dirty) await api.quizzes.update(id, payload());
      const q = await api.quizzes.aiEdit(id, text.trim());
      setQuiz(q); setDraft({ title: q.title, questions: q.questions }); setDirty(false); setPrompt('');
      notify(`Quiz updated by ${q.engine === 'local' ? 'the offline engine' : q.engine}`, 'success');
    } catch (e) { notify(e.message, 'error'); } finally { setBusy(''); }
  };

  return (
    <div className="qe">
      <div className="qe-top">
        <button className="text-button" onClick={onBack}><ArrowLeft size={14} /> All quizzes</button>
        <span className="grow" />
        <button className="secondary-button sm" onClick={() => onPlay(id)} disabled={dirty || !draft.questions.length}><Play size={13} /> Take quiz</button>
        <button className="primary-button sm" onClick={save} disabled={!dirty || busy === 'save'}>{busy === 'save' ? <Loader2 size={13} className="spin" /> : <Save size={13} />} Save{dirty ? '' : 'd'}</button>
      </div>
      <input className="input qe-title" value={draft.title} onChange={(e) => edit({ ...draft, title: e.target.value })} aria-label="Quiz title" />

      <div className="qe-ai">
        <label htmlFor="qe-prompt"><Wand2 size={14} /> Ask the AI to change this quiz</label>
        <div className="qe-ai-row">
          <input id="qe-prompt" className="input" value={prompt} placeholder="e.g. make every question about chapter 2 harder" onChange={(e) => setPrompt(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && askAI()} />
          <button className="primary-button" onClick={() => askAI()} disabled={!prompt.trim() || busy === 'ai'}>{busy === 'ai' ? <Loader2 size={14} className="spin" /> : <Sparkles size={14} />} Apply</button>
        </div>
        <div className="qe-chips">{SUGGESTIONS.map((s) => <button key={s} className="chip" onClick={() => askAI(s)} disabled={busy === 'ai'}>{s}</button>)}</div>
      </div>

      {draft.questions.length === 0 && <EmptyState icon={ListChecks} title="No questions yet" description="Add one by hand below, or ask the AI to write some." />}
      {draft.questions.map((q, i) => (
        <QuestionEditor key={q.id} q={q} index={i} total={draft.questions.length} onChange={(n) => setQ(i, n)}
          onMove={(d) => { const a = [...draft.questions]; [a[i], a[i + d]] = [a[i + d], a[i]]; edit({ ...draft, questions: a }); }}
          onRemove={() => edit({ ...draft, questions: draft.questions.filter((_, k) => k !== i) })} />
      ))}
      <div className="qe-add">
        {Object.entries(TYPE_LABEL).map(([k, v]) => <button key={k} className="secondary-button sm" onClick={() => edit({ ...draft, questions: [...draft.questions, blankQuestion(k)] })}><Plus size={13} /> {v}</button>)}
      </div>
      {quiz?.source?.kind === 'ai' && <small className="muted">First written by {quiz.source.engine === 'local' ? 'the offline engine' : quiz.source.engine}.</small>}
    </div>
  );
}

function Player({ id, onBack }) {
  const { notify } = useApp();
  const [quiz, setQuiz] = useState(null);
  useEffect(() => { api.quizzes.get(id).then(setQuiz).catch((e) => notify(e.message, 'error')); }, [id]); // eslint-disable-line
  if (!quiz) return <Skeleton h={240} />;
  return (
    <div className="qe">
      <div className="qe-top"><button className="text-button" onClick={onBack}><ArrowLeft size={14} /> All quizzes</button></div>
      <h2 className="qe-h">{quiz.title}</h2>
      <QuizRunner questions={quiz.questions} onExit={onBack} exitLabel="Done"
        onDone={async (score, total, answers) => {
          if (!answers.length) return [];
          try { return (await api.quizzes.attempt(id, score, Math.max(1, total), answers)).answers; }
          catch (e) { notify(`This attempt was not saved: ${e.message}`, 'error'); return []; }
        }} />
    </div>
  );
}

function NewQuiz({ open, onClose, onCreated }) {
  const { notify } = useApp();
  const docs = useQuery(() => api.documents.list({ sort: 'recent' }), []);
  const ready = (docs.data || []).filter((d) => d.status === 'ready');
  const [mode, setMode] = useState('ai');
  const [f, setF] = useState({ document_id: '', count: 8, difficulty: 'medium', focus: '', title: '', kinds: ['multiple_choice', 'true_false', 'short_answer'] });
  const [busy, setBusy] = useState(false);
  const set = (p) => setF((s) => ({ ...s, ...p }));
  const toggleKind = (k) => set({ kinds: f.kinds.includes(k) ? f.kinds.filter((x) => x !== k) : [...f.kinds, k] });

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const q = mode === 'ai'
        ? await api.quizzes.generate({ document_id: f.document_id || ready[0]?.id, count: Number(f.count), difficulty: f.difficulty, focus: f.focus, kinds: f.kinds, title: f.title || undefined })
        : await api.quizzes.create({ title: f.title || 'Untitled quiz', questions: [] });
      onCreated(q);
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };
  const canAI = mode === 'manual' || (ready.length > 0 && f.kinds.length > 0);
  return (
    <Modal open={open} onClose={onClose} title="New quiz" size="md"
      footer={<><button className="secondary-button" onClick={onClose}>Cancel</button><button className="primary-button" form="newquiz" disabled={busy || !canAI}>{busy ? <Loader2 size={14} className="spin" /> : mode === 'ai' ? <Sparkles size={14} /> : <Plus size={14} />} {mode === 'ai' ? 'Write the quiz' : 'Create'}</button></>}>
      <form id="newquiz" className="stack" onSubmit={submit}>
        <Segmented value={mode} onChange={setMode} label="How to make it" options={[{ value: 'ai', label: 'AI writes it', icon: Sparkles }, { value: 'manual', label: 'From scratch', icon: Pencil }]} />
        <Field label="Title (optional)"><input className="input" value={f.title} onChange={(e) => set({ title: e.target.value })} placeholder={mode === 'ai' ? 'The AI will name it' : 'Untitled quiz'} /></Field>
        {mode === 'ai' && (
          <>
            {ready.length === 0 ? <p className="muted">Upload a document first, then the AI can write a quiz from it.</p> : (
              <Field label="From which book?"><select className="input" value={f.document_id || ready[0].id} onChange={(e) => set({ document_id: e.target.value })}>{ready.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}</select></Field>
            )}
            <div className="qn-row">
              <Field label="Questions"><input className="input" type="number" min={2} max={20} value={f.count} onChange={(e) => set({ count: e.target.value })} /></Field>
              <Field label="Difficulty"><Segmented size="sm" value={f.difficulty} onChange={(v) => set({ difficulty: v })} label="Difficulty" options={['easy', 'medium', 'hard']} /></Field>
            </div>
            <Field label="Question types">
              <div className="qe-chips">{Object.entries(TYPE_LABEL).map(([k, v]) => <button type="button" key={k} className={`chip ${f.kinds.includes(k) ? 'on' : ''}`} aria-pressed={f.kinds.includes(k)} onClick={() => toggleKind(k)}>{v}</button>)}</div>
            </Field>
            <Field label="What should it focus on? (optional)"><textarea className="input" rows={2} value={f.focus} onChange={(e) => set({ focus: e.target.value })} placeholder="e.g. the causes of the war, or definitions only" /></Field>
          </>
        )}
      </form>
    </Modal>
  );
}

export default function QuizStudio({ startWith }) {
  const { notify, dataVersion } = useApp();
  const [version, setVersion] = useState(0);
  const list = useQuery(() => api.quizzes.list(), [version, dataVersion]);
  const [view, setView] = useState(startWith ? { mode: 'play', id: startWith } : { mode: 'list' });
  const [creating, setCreating] = useState(false);
  const items = list.data?.items || [];
  const back = () => { setView({ mode: 'list' }); setVersion((v) => v + 1); };

  if (view.mode === 'edit') return <Editor id={view.id} onBack={back} onPlay={(id) => setView({ mode: 'play', id })} />;
  if (view.mode === 'play') return <Player id={view.id} onBack={back} />;
  return (
    <div className="qz">
      <div className="qz-top">
        <p className="muted">Quizzes the AI writes from your books — change them with a prompt, or edit every question yourself.</p>
        <button className="primary-button" onClick={() => setCreating(true)}><Plus size={15} /> New quiz</button>
      </div>
      {list.loading && !list.data ? <Skeleton h={120} /> : items.length === 0 ? (
        <EmptyState icon={ListChecks} title="No quizzes yet" description="Let the AI write one from a book, or start from scratch." action="New quiz" onAction={() => setCreating(true)} />
      ) : (
        <div className="qz-grid">
          {items.map((q) => (
            <article key={q.id} className="qz-card">
              <div><span className="qz-tag">{q.source?.kind === 'manual' ? 'Manual' : q.source?.kind === 'lesson' ? 'From lesson' : 'AI'}</span><h3>{q.title}</h3></div>
              <p className="muted">{q.count} {q.count === 1 ? 'question' : 'questions'}{q.best != null ? ` · best ${Math.round(q.best * 100)}%` : ''}{q.attempts ? ` · ${q.attempts} ${q.attempts === 1 ? 'try' : 'tries'}` : ''}</p>
              <div className="qz-actions">
                <button className="primary-button sm" onClick={() => setView({ mode: 'play', id: q.id })} disabled={!q.count}><Play size={13} /> Take</button>
                <button className="secondary-button sm" onClick={() => setView({ mode: 'edit', id: q.id })}><Pencil size={13} /> Edit</button>
                <button className="icon-ghost sm q-delete" aria-label={`Delete ${q.title}`} onClick={async () => { if (window.confirm(`Delete “${q.title}”?`)) { await api.quizzes.remove(q.id).catch((e) => notify(e.message, 'error')); setVersion((v) => v + 1); } }}><Trash2 size={14} /></button>
              </div>
            </article>
          ))}
        </div>
      )}
      <NewQuiz open={creating} onClose={() => setCreating(false)} onCreated={(q) => { setCreating(false); setView({ mode: 'edit', id: q.id }); }} />
    </div>
  );
}
