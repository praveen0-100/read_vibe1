// Concept lesson: the AI analyses the concepts of a book or chapter and explains each one with a picture, an analogy and an
// example; then a mind map, a narrated "video" (pictures + captions + read-aloud) and a multiple-choice quiz.
import React, { useEffect, useRef, useState } from 'react';
import { BookmarkPlus, ChevronLeft, ChevronRight, Lightbulb, Pause, Play, Sparkles } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { artSrc, DECK_THEMES, THEME_KEYS } from '../../lib/deckThemes';
import { speak, speakable, speechSupported } from '../../lib/speech';
import { ErrorState, Segmented } from '../ui';
import QuizRunner from '../study/QuizRunner';
import MindMap from './MindMap';
import { AILoading, useAIRequest } from './tools';

const STAGES = ['Reading the text…', 'Finding the key concepts…', 'Writing simple explanations…', 'Choosing pictures…', 'Preparing the video and quiz…'];
const KIND = { definition: 'Definition', principle: 'Principle', process: 'Process', example: 'Example', cause: 'Cause', effect: 'Effect', claim: 'Claim', person: 'Person' };

function Concepts({ lesson, theme }) {
  return (
    <div className="ls-concepts">
      {lesson.overview && <p className="ls-overview">{lesson.overview}</p>}
      {lesson.concepts.map((c, i) => (
        <article key={c.id} className="ls-card">
          <img src={artSrc(c.image, theme, 640, 300)} alt="" loading="lazy" />
          <div className="ls-body">
            <div className="ls-head"><span className="ls-num">{i + 1}</span><h4>{c.name}</h4>{KIND[c.kind] && <span className="ls-kind">{KIND[c.kind]}</span>}</div>
            <p>{c.simple}</p>
            {c.analogy && <p className="ls-analogy"><Lightbulb size={13} /> <span><b>Think of it like</b> {c.analogy.replace(/^(it.?s |is |are )?(just )?like( a| an)? /i, (m, _p, _j, art) => (art ? art.trim() + ' ' : ''))}</span></p>}
            {c.example && <p className="ls-example"><b>Example.</b> {c.example}</p>}
            {c.takeaway && <p className="ls-take">★ {c.takeaway}</p>}
            {c.builds_on?.length > 0 && <small className="muted">Builds on: {c.builds_on.join(', ')}</small>}
          </div>
        </article>
      ))}
    </div>
  );
}

/** A narrated slideshow: each scene shows a picture and caption while the narration is read aloud, then moves on. */
function Video({ scenes, theme }) {
  const [i, setI] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const cancel = useRef(() => {});
  const timer = useRef(null);
  const scene = scenes[i];

  const stop = () => { cancel.current?.(); cancel.current = () => {}; clearInterval(timer.current); };
  useEffect(() => {
    if (!playing || !scene) return undefined;
    const words = scene.narration.split(/\s+/).length;
    const total = Math.max(3500, words * 380);
    const t0 = Date.now();
    setProgress(0);
    timer.current = setInterval(() => setProgress(Math.min(1, (Date.now() - t0) / total)), 120);
    const next = () => { clearInterval(timer.current); if (i < scenes.length - 1) setI(i + 1); else { setPlaying(false); setProgress(1); } };
    if (speechSupported) cancel.current = speak(speakable(scene.narration), { onEnd: next });
    else { const w = setTimeout(next, total); cancel.current = () => clearTimeout(w); }
    return stop;
  }, [playing, i]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => stop, []);

  const go = (n) => { stop(); setProgress(0); setI(Math.max(0, Math.min(scenes.length - 1, n))); };
  if (!scene) return <p className="muted">No video scenes were made for this text.</p>;
  return (
    <div className="ls-video">
      <div className="ls-stage" style={{ '--vp': progress }}>
        <img key={scene.id + theme} src={artSrc(scene.image, theme, 960, 540)} alt="" className="ls-kb" />
        <div className="ls-shade" />
        <div className="ls-cap" key={`c${scene.id}`}><small>{i + 1} / {scenes.length}</small><strong>{scene.title}</strong><p>{scene.narration}</p></div>
        <div className="ls-bar" aria-hidden="true"><i style={{ width: `${((i + progress) / scenes.length) * 100}%` }} /></div>
      </div>
      <div className="ls-controls">
        <button className="icon-ghost" onClick={() => go(i - 1)} disabled={i === 0} aria-label="Previous scene"><ChevronLeft size={18} /></button>
        <button className="primary-button" onClick={() => { if (!playing && i === scenes.length - 1 && progress >= 1) setI(0); setPlaying((p) => !p); if (playing) stop(); }}>
          {playing ? <><Pause size={15} /> Pause</> : <><Play size={15} /> {i > 0 ? 'Resume' : 'Play video'}</>}
        </button>
        <button className="icon-ghost" onClick={() => go(i + 1)} disabled={i === scenes.length - 1} aria-label="Next scene"><ChevronRight size={18} /></button>
      </div>
      <div className="ls-dots" role="tablist" aria-label="Scenes">{scenes.map((s, n) => <button key={s.id} className={n === i ? 'on' : ''} onClick={() => go(n)} aria-label={`Scene ${n + 1}: ${s.title}`} title={s.title} />)}</div>
      {!speechSupported && <small className="muted">This browser can’t read aloud, so the scenes advance on a timer.</small>}
    </div>
  );
}

export default function LessonView({ ctx, saveNote, openChapter }) {
  const { notify } = useApp();
  const [state, run] = useAIRequest();
  const [tab, setTab] = useState('concepts');
  const [theme, setTheme] = useState('aurora');
  const go = () => run(() => api.ai.lesson(ctx.documentId, ctx.chapterIndex), STAGES);
  useEffect(() => { go(); }, [ctx.documentId, ctx.chapterIndex]); // eslint-disable-line
  const d = state.data;

  const saveQuiz = async () => {
    try {
      await api.quizzes.create({ title: d.quiz.title, document_id: ctx.documentId, questions: d.quiz.questions, source: { kind: 'lesson', engine: d.engine } });
      notify('Saved to Study → Quizzes', 'success');
    } catch (e) { notify(e.message, 'error'); }
  };

  if (state.loading) return <AILoading stage={state.stage} />;
  if (state.error) return <ErrorState error={state.error} compact onRetry={go} />;
  if (!d) return <button className="primary-button full-width" onClick={go}><Sparkles size={15} /> Explain the concepts in {ctx.scopeLabel}</button>;
  return (
    <div className="ai-view ls">
      <Segmented size="sm" value={tab} onChange={setTab} label="Lesson parts" options={[
        { value: 'concepts', label: `Concepts (${d.concepts.length})` }, { value: 'mindmap', label: 'Mind map' },
        { value: 'video', label: 'Video' }, { value: 'quiz', label: `MCQs (${d.quiz.questions.length})` },
      ]} />
      {(tab === 'concepts' || tab === 'video') && (
        <label className="ls-theme">Picture style
          <select className="input" value={theme} onChange={(e) => setTheme(e.target.value)}>{THEME_KEYS.map((k) => <option key={k} value={k}>{DECK_THEMES[k].name}</option>)}</select>
        </label>
      )}
      {tab === 'concepts' && <Concepts lesson={d} theme={theme} />}
      {tab === 'mindmap' && <MindMap data={d.mindmap} title={d.title} onOpenChapter={openChapter} />}
      {tab === 'video' && <Video scenes={d.scenes} theme={theme} />}
      {tab === 'quiz' && (
        <>
          <QuizRunner questions={d.quiz.questions} onDone={(score, total) => total && api.agent.event('quiz', { score, total, chapter_index: ctx.chapterIndex }, ctx.documentId)} />
          <button className="secondary-button full-width" onClick={saveQuiz}><BookmarkPlus size={14} /> Save as a quiz in Study</button>
        </>
      )}
      <div className="ls-foot">
        <small className="muted">Written by {d.engine === 'local' ? 'the offline engine' : d.engine}.</small>
        <button className="text-button" onClick={go}><Sparkles size={12} /> Redo</button>
        {saveNote && <button className="text-button" onClick={() => saveNote({ title: `Lesson · ${d.title}`, category: 'AI Insight', note_type: 'lesson', ai_payload: d, content: `${d.overview}\n\n${d.concepts.map((c) => `- ${c.name}: ${c.simple}`).join('\n')}` })}><BookmarkPlus size={12} /> Save to notebook</button>}
      </div>
    </div>
  );
}
