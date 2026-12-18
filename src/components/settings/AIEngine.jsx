// Settings → AI engine: which model answers, whether it is reachable right now, and how to switch Groq, Gemini, Claude and ChatGPT on.
import React, { useState } from 'react';
import { CheckCircle2, CircleAlert, Loader2, Zap } from 'lucide-react';
import { api } from '../../api/client';
import { useQuery } from '../../hooks/useAsync';

const MODELS = [
  { id: 'groq', name: 'Groq', note: 'Fast open models. Free tier.', env: 'READVIBE_GROQ_API_KEY', link: 'console.groq.com/keys' },
  { id: 'gemini', name: 'Google Gemini', note: 'Gemini Flash. Free tier from Google AI Studio.', env: 'READVIBE_GEMINI_API_KEY', link: 'aistudio.google.com/apikey' },
  { id: 'claude', name: 'Claude', note: 'Anthropic Claude Haiku. Billed to your key; also powers the Vibe agent.', env: 'READVIBE_ANTHROPIC_API_KEY', link: 'console.anthropic.com' },
  { id: 'chatgpt', name: 'ChatGPT', note: 'OpenAI GPT-4o mini. Billed to your key; the same key unlocks OpenAI voices.', env: 'READVIBE_OPENAI_API_KEY', link: 'platform.openai.com/api-keys' },
];

export default function AIEngine() {
  const status = useQuery(() => api.ai.status(), []);
  const [test, setTest] = useState(null); // { loading } | result
  const s = status.data;
  const keyed = s?.keyed || { groq: !!s?.groq };
  const anyKey = MODELS.some((m) => keyed[m.id]);
  const primary = MODELS.find((m) => keyed[m.id]);
  const run = async () => {
    setTest({ loading: true });
    try { setTest(await api.ai.test()); } catch (e) { setTest({ ok: false, detail: e.message }); }
    status.reload();
  };
  const answeredBy = test?.ok ? String(test.provider || '') : '';
  const backup = !!(test?.ok && primary && !answeredBy.toLowerCase().startsWith(primary.name.split(' ').pop().toLowerCase()));
  const primaryError = s?.providers?.find((p) => p.name === primary?.id)?.last_error;
  return (
    <section className="setting-section ai-engine">
      <div><h2>AI engine</h2><p>One model answers summaries, explanations, meanings, chat, mind maps, quizzes, slides and translation. If it is busy or fails, the next one takes over, so the AI keeps working.</p></div>
      <div className="setting-rows">
        <div className="ae-now">
          <span className={`ae-dot ${anyKey ? 'on' : ''}`} aria-hidden="true" />
          <div>
            <strong>{s ? (s.llm ? s.provider : 'Built-in engine (no network AI)') : 'Checking…'}</strong>
            <small>{anyKey ? `${primary.name} answers first. The other models you add, the free public endpoints and the built-in engine back it up.` : 'No model key is set. Free public endpoints answer, with the built-in engine as a last resort.'}</small>
          </div>
          <button className="secondary-button small" onClick={run} disabled={test?.loading}>{test?.loading ? <Loader2 size={13} className="spin" /> : <Zap size={13} />} Test now</button>
        </div>
        {test && !test.loading && (
          <p className={`ae-result ${test.ok && !backup ? 'ok' : 'bad'}`} role="status">
            {test.ok && !backup ? <CheckCircle2 size={15} /> : <CircleAlert size={15} />}
            {!test.ok ? (test.detail || 'The AI did not answer.')
              : backup ? `${primary.name} did not answer — ${test.provider} did (${test.ms} ms). ${primaryError || `Check the ${primary.name} key.`}`
              : `${test.provider} answered in ${test.ms} ms.`}
          </p>
        )}
        <ul className="ae-models">
          {MODELS.map((m) => {
            const p = s?.providers?.find((x) => x.name === m.id);
            return (
              <li key={m.id} className={keyed[m.id] ? 'on' : ''}>
                <div>
                  <b>{m.name}</b>
                  <span className={`ae-tag ${keyed[m.id] ? 'on' : ''}`}>{keyed[m.id] ? 'Connected' : 'Not connected'}</span>
                  <small>{m.note}</small>
                  {keyed[m.id] && p && <small>Model: {p.model}{p.cooling_down_s > 0 ? ` · paused ${p.cooling_down_s}s` : ''}</small>}
                  {keyed[m.id] && p?.last_error && <small className="ae-err">{p.last_error}</small>}
                  {!keyed[m.id] && <small>Get a key at {m.link}, add <code>{m.env}=your-key</code> to <code>backend/.env</code> (on Render: an environment variable), then restart the API.</small>}
                </div>
              </li>
            );
          })}
        </ul>
        {s?.providers?.some((p) => !MODELS.some((m) => m.id === p.name)) && (
          <ul className="ae-list">
            {s.providers.filter((p) => !MODELS.some((m) => m.id === p.name)).map((p) => (
              <li key={p.name}><b>{p.name}</b> <span>{p.model}</span>{p.cooling_down_s > 0 && <em>paused {p.cooling_down_s}s</em>}{p.last_error && <small>{p.last_error}</small>}</li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
