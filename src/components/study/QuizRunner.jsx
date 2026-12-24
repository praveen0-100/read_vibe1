// Take a quiz: answer, check, see the score and explanations. Used by the Study quizzes and by the concept lesson.
import React, { useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, RotateCcw } from 'lucide-react';
import { api } from '../../api/client';
import { paragraphLink } from '../../lib/jump';

/** `onDone(score, total, answers)` may return the marked answers; those that carry a paragraph get a link to it. */
export default function QuizRunner({ questions, onDone, onExit, exitLabel = 'Back' }) {
  const [answers, setAnswers] = useState({});
  const [checked, setChecked] = useState(false);
  const [grades, setGrades] = useState({});
  const [places, setPlaces] = useState({});
  const attempt = useRef(0);
  const objective = useMemo(() => questions.filter((q) => q.type !== 'short_answer'), [questions]);
  const score = objective.filter((q) => answers[q.id] === q.correct).length;

  const check = async () => {
    const mine = ++attempt.current;
    setChecked(true);
    const short = questions.filter((q) => q.type === 'short_answer' && answers[q.id]?.trim());
    const results = await Promise.all(short.map((q) => api.ai.grade(answers[q.id], q.answer).catch(() => null)));
    const g = {};
    short.forEach((q, i) => { if (results[i]) g[q.id] = results[i]; });
    if (mine === attempt.current) setGrades(g);
    const given = questions.filter((q) => answers[q.id] != null && (q.type !== 'short_answer' || g[q.id]))
      .map((q) => (q.type === 'short_answer' ? { id: q.id, score: g[q.id].score } : { id: q.id, choice: answers[q.id] }));
    const marked = await onDone?.(score, objective.length, given);
    if (mine === attempt.current && Array.isArray(marked)) setPlaces(Object.fromEntries(marked.filter((a) => a.score < 0.6 && a.paragraph_index != null).map((a) => [a.id, a])));
  };
  const retry = () => { attempt.current += 1; setAnswers({}); setChecked(false); setGrades({}); setPlaces({}); };

  if (!questions.length) return <p className="muted">This quiz has no questions yet.</p>;
  return (
    <div className="quiz-view qr">
      {questions.map((x, qi) => (
        <div key={x.id} className="quiz-question">
          <div className="q-number">Q{qi + 1} · {x.type.replace('_', ' ')}</div>
          <p className="q-text">{x.question}</p>
          {x.type !== 'short_answer' ? (
            <div className="q-options">
              {x.options.map((opt, oi) => {
                const cls = checked ? (oi === x.correct ? 'correct' : answers[x.id] === oi ? 'wrong' : '') : answers[x.id] === oi ? 'selected' : '';
                return (
                  <button key={oi} className={`q-option ${cls}`} disabled={checked} onClick={() => setAnswers((a) => ({ ...a, [x.id]: oi }))} aria-pressed={answers[x.id] === oi}>
                    <span className="opt-letter">{String.fromCharCode(65 + oi)}</span>{opt}
                  </button>
                );
              })}
            </div>
          ) : (
            <textarea className="input" rows={3} placeholder="Your answer…" disabled={checked} value={answers[x.id] || ''} onChange={(e) => setAnswers((a) => ({ ...a, [x.id]: e.target.value }))} />
          )}
          {checked && (
            <div className="q-feedback">
              {x.type === 'short_answer' ? (
                <>
                  {grades[x.id] && <strong>{Math.round(grades[x.id].score * 100)}% · {grades[x.id].feedback}</strong>}
                  <p><em>Model answer:</em> {x.answer}</p>
                </>
              ) : x.explanation && <p>{x.explanation}</p>}
              {places[x.id] && <Link className="text-button" to={paragraphLink(places[x.id])}><BookOpen size={12} /> Read this part again</Link>}
            </div>
          )}
        </div>
      ))}
      {!checked ? (
        <button className="primary-button full-width" onClick={check} disabled={!Object.keys(answers).length}>Check answers ({Object.keys(answers).length}/{questions.length})</button>
      ) : (
        <div className="quiz-score">
          <strong>{score}/{objective.length}</strong>
          <span>{objective.length && score === objective.length ? 'Perfect — you know this.' : score >= objective.length / 2 ? 'Good work — review the misses above.' : 'Worth another look — then try again.'}</span>
          <div className="result-actions">
            <button className="secondary-button small" onClick={retry}><RotateCcw size={13} /> Retry</button>
            {onExit && <button className="secondary-button small" onClick={onExit}>{exitLabel}</button>}
          </div>
        </div>
      )}
    </div>
  );
}
