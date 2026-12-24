// Study → Coach: what to do today, the days up to the exam, and the topics that keep going wrong with their exact paragraphs.
import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { BookOpen, CalendarDays, Check, ClipboardCheck, Layers, ListChecks, Loader2, Pencil, Target, Trash2 } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { useQuery } from '../../hooks/useAsync';
import { addDays, isoDay, shortDay } from '../../lib/dates';
import { paragraphLink } from '../../lib/jump';
import { EmptyState, ErrorState, Field, Modal, ProgressBar, Skeleton } from '../ui';

const ICON = { read: BookOpen, cards: Layers, weak: Target, quiz: ListChecks, test: ClipboardCheck };

function describe(t) {
  if (t.kind === 'read') return { title: `Read ${t.document_title}`, detail: `${t.chapter_title}${t.ends_chapter ? ', to the end of the chapter' : ''}` };
  if (t.kind === 'cards') return { title: `Review ${t.cards} ${t.cards === 1 ? 'flashcard' : 'flashcards'}`, detail: 'Due in your spaced-repetition schedule' };
  if (t.kind === 'weak') return { title: `Go over “${t.label}”`, detail: `${t.document_title} · ${t.chapter_title}` };
  if (t.kind === 'quiz') return { title: 'Take a short quiz', detail: t.document_title };
  return { title: 'Take a practice test', detail: 'Weak topics first' };
}

function PlanForm({ plan, docs, onClose, onSaved }) {
  const { notify } = useApp();
  const today = isoDay();
  const [f, setF] = useState(() => ({ title: plan?.title || '', exam_date: plan?.exam_date > today ? plan.exam_date : addDays(today, 14), minutes: plan?.minutes_per_day || 45, ids: (plan?.document_ids || []).filter((id) => docs.some((d) => d.id === id)) }));
  const [busy, setBusy] = useState(false);
  const set = (p) => setF((s) => ({ ...s, ...p }));
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.study.coach.save(today, { title: f.title.trim() || 'My exam', exam_date: f.exam_date, document_ids: f.ids, minutes_per_day: Number(f.minutes) });
      onSaved();
    } catch (err) { notify(err.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <Modal open onClose={onClose} title={plan ? 'Change the plan' : 'Plan for an exam'} size="md"
      footer={<><button className="secondary-button" onClick={onClose}>Cancel</button><button className="primary-button" form="coach-plan" disabled={busy || !f.ids.length}>{busy && <Loader2 size={14} className="spin" />} {plan ? 'Update plan' : 'Make the plan'}</button></>}>
      <form id="coach-plan" className="stack" onSubmit={submit}>
        <Field label="What is it for?"><input className="input" maxLength={120} value={f.title} placeholder="e.g. Data structures, semester 7" onChange={(e) => set({ title: e.target.value })} /></Field>
        <div className="co-row">
          <Field label="Exam date"><input className="input" type="date" required min={addDays(today, 1)} max={addDays(today, 730)} value={f.exam_date} onChange={(e) => set({ exam_date: e.target.value })} /></Field>
          <Field label="Minutes a day"><input className="input" type="number" required min={10} max={480} value={f.minutes} onChange={(e) => set({ minutes: e.target.value })} /></Field>
        </div>
        <fieldset className="co-books">
          <legend>Books to cover, in reading order</legend>
          {docs.map((d) => {
            const at = f.ids.indexOf(d.id);
            return (
              <button type="button" key={d.id} role="checkbox" aria-checked={at >= 0} className={at >= 0 ? 'on' : ''} disabled={at < 0 && f.ids.length >= 12}
                onClick={() => set({ ids: at >= 0 ? f.ids.filter((x) => x !== d.id) : [...f.ids, d.id] })}><i>{at >= 0 ? at + 1 : ''}</i><span>{d.title}</span></button>
            );
          })}
        </fieldset>
      </form>
    </Modal>
  );
}

export default function CoachPanel({ onCards, onQuiz }) {
  const { notify, dataVersion } = useApp();
  const navigate = useNavigate();
  const today = isoDay();
  const coach = useQuery(() => api.study.coach.get(today), [today, dataVersion]);
  const docs = useQuery(() => api.documents.list({ sort: 'recent' }), [dataVersion]);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState('');
  const ready = (docs.data || []).filter((d) => d.status === 'ready');

  if (coach.error && !coach.data) return <ErrorState error={coach.error} onRetry={coach.reload} />;
  if (!coach.data) return <Skeleton h={300} />;
  const { plan, weak, answered } = coach.data;
  const over = plan && plan.days_left <= 0;

  const run = async (key, work) => {
    setBusy(key);
    try { await work(); } catch (e) { notify(e.message, 'error'); } finally { setBusy(''); }
  };
  const practise = (key, body) => run(key, async () => onQuiz((await api.study.coach.practice(body)).id));
  const topicQuiz = (t) => ({ document_id: t.document_id, chapter_index: t.chapter_index, from_paragraph: t.from_paragraph, to_paragraph: t.to_paragraph });
  const start = (t) => {
    if (t.kind === 'cards') onCards();
    else if (t.kind === 'quiz') practise(t.id, { document_id: t.document_id });
    else if (t.kind === 'test') practise(t.id, { count: 15 });
    else navigate(paragraphLink(t));
  };
  const tick = (t) => run(`tick-${t.id}`, async () => { await api.study.coach.tick(today, t.id, !t.done); await coach.reload(); });
  const remove = () => window.confirm('Delete this study plan? Your cards, quizzes and progress stay.') && run('plan', async () => { await api.study.coach.remove(); await coach.reload(); });
  const done = plan ? plan.tasks.filter((t) => t.done).length : 0;

  return (
    <div className="co">
      {plan ? (
        <section className="co-plan">
          <header>
            <div className="co-count"><b>{Math.max(0, plan.days_left)}</b><small>{plan.days_left === 1 ? 'day left' : 'days left'}</small></div>
            <div className="co-title"><h2>{plan.title}</h2><p className="muted">{shortDay(plan.exam_date)} · {plan.minutes_per_day} minutes a day</p></div>
            <div className="co-tools">
              <button className="icon-ghost" onClick={() => setEditing(true)} aria-label="Change the plan" title="Change the plan"><Pencil size={15} /></button>
              <button className="icon-ghost" onClick={remove} aria-label="Delete the plan" title="Delete the plan"><Trash2 size={15} /></button>
            </div>
          </header>
          {over ? <p>This exam date has passed. Change the plan to set the next one.</p> : <>
            {plan.suggested_minutes && (
              <p className="co-short" role="status">At {plan.minutes_per_day} minutes a day, about {plan.unplanned_minutes} minutes of reading will not fit before the exam. {plan.suggested_minutes} minutes a day would cover it.</p>
            )}
            <h3>Today</h3>
            {plan.tasks.length > 0 && <ProgressBar value={(done / plan.tasks.length) * 100} thin label={`${done} of ${plan.tasks.length} done`} />}
            {plan.tasks.length === 0 ? <p className="muted">Nothing left to do today.</p> : (
              <ul className="co-tasks">
                {plan.tasks.map((t) => {
                  const Icon = ICON[t.kind];
                  const d = describe(t);
                  return (
                    <li key={t.id} className={t.done ? 'done' : ''}>
                      <button className="co-tick" role="checkbox" aria-checked={t.done} aria-label={`${d.title} done`} disabled={!!busy} onClick={() => tick(t)}>{t.done && <Check size={14} />}</button>
                      <button className="co-task" disabled={!!busy} onClick={() => start(t)}>
                        {busy === t.id ? <Loader2 size={16} className="spin" /> : <Icon size={16} />}
                        <span><strong>{d.title}</strong><small>{d.detail}</small></span><em>{t.minutes} min</em>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            {plan.ahead.length > 0 && (
              <details className="co-ahead">
                <summary>Next {plan.ahead.length} {plan.ahead.length === 1 ? 'day' : 'days'}</summary>
                <ol>{plan.ahead.map((d) => (
                  <li key={d.date}><b>{shortDay(d.date)}</b><span>{d.tasks.length ? d.tasks.map((t) => describe(t).title).join(', ') : 'Free'}</span><em>{d.minutes} min</em></li>
                ))}</ol>
                <p className="muted">These days are worked out again every morning from what you have read and got wrong.</p>
              </details>
            )}
          </>}
        </section>
      ) : (
        <EmptyState icon={CalendarDays} title="Plan for an exam" action={ready.length ? 'Make a plan' : undefined} onAction={() => setEditing(true)}
          description={ready.length ? 'Pick the date and the books. You get a short list for each day: what to read, which cards to review and which topics to repeat.' : 'Add a book to your library first.'} />
      )}

      <section className="co-weak">
        <h2>Topics to work on</h2>
        {weak.length === 0 ? (
          <p className="muted">{answered ? 'No weak topics right now.' : 'Take a quiz or review some flashcards. What you get wrong shows up here with the paragraph that explains it.'}</p>
        ) : (
          <ul>
            {weak.map((t) => (
              <li key={t.id}>
                <div className="co-topic"><h3>{t.label}</h3><span>{Math.round(t.strength * 100)}%</span></div>
                <ProgressBar value={t.strength * 100} thin label={`Strength of ${t.label}`} />
                <small className="muted">{t.document_title} · {t.chapter_title} · missed {t.missed} of {t.answered}</small>
                <blockquote>{t.excerpt}</blockquote>
                <div className="co-actions">
                  <button className="secondary-button sm" onClick={() => navigate(paragraphLink(t))}><BookOpen size={13} /> Read the paragraph</button>
                  <button className="secondary-button sm" disabled={!!busy} onClick={() => practise(t.id, topicQuiz(t))}>{busy === t.id ? <Loader2 size={13} className="spin" /> : <ListChecks size={13} />} Practise</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      {editing && <PlanForm plan={plan} docs={ready} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); coach.reload(); }} />}
    </div>
  );
}
