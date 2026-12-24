// Settings → Audio: the most human voices. Shows which engines the server has, why one is off, and lets the listener turn them off.
import React from 'react';
import { api } from '../../api/client';
import { useQuery } from '../../hooks/useAsync';

const HOW = {
  sarvam: { note: 'Narrators made for Tamil, Telugu, Malayalam, Kannada and other Indian languages. The only voices for Punjabi and Odia. Free credits on sign-up, then paid.', env: 'READVIBE_SARVAM_API_KEY', link: 'dashboard.sarvam.ai' },
  gemini: { note: 'Expressive voices in every language except Urdu. Has a free tier.', env: 'READVIBE_GEMINI_API_KEY', link: 'aistudio.google.com/apikey' },
  orpheus: { note: 'Expressive American English, on Groq.', env: 'READVIBE_GROQ_API_KEY', link: 'console.groq.com/keys' },
};
const STATE = { on: 'Ready', untried: 'Key found, not used yet', resting: 'Paused', off: 'Not connected' };

export default function HumanVoices({ on, onChange }) {
  const { data } = useQuery(() => api.tts.status(), []);
  if (!data?.human) return null;
  return (
    <div className="voice-langs" role="group" aria-label="Human voices">
      <div className="voice-langs-head"><strong>Human voices</strong><small>When one is ready it reads in place of the free voice you chose, in the same language and gender. If it stops, the free voice carries on.</small></div>
      <label className="hv-switch"><input type="checkbox" role="switch" checked={on} onChange={(e) => onChange(e.target.checked)} /> Use human voices when they are ready</label>
      <ul className="ae-models">
        {data.human.map((e) => (
          <li key={e.id} className={e.state === 'on' ? 'on' : ''}>
            <div>
              <b>{e.name}</b>
              <span className={`ae-tag ${e.state === 'on' ? 'on' : ''}`}>{STATE[e.state]}</span>
              <small>{HOW[e.id].note}</small>
              {e.reason && <small className="ae-err">{e.reason}</small>}
              {e.id === 'orpheus' && (e.state === 'untried' || /terms/i.test(e.reason)) && <small>Its terms must be accepted once, by the owner of the key: <a href="https://console.groq.com/playground?model=canopylabs%2Forpheus-v1-english" target="_blank" rel="noreferrer">open the Groq console</a>.</small>}
              {e.state === 'off' && <small>Get a key at {HOW[e.id].link}, add <code>{HOW[e.id].env}=your-key</code> to <code>backend/.env</code> (on Render: an environment variable), then restart the API.</small>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
