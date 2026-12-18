// The whole audio section in one panel, for every reader mode (Reader, Zen, Vibe) and the phone player:
//   Play   – transport, speed, sleep timer, auto-read / auto-advance, audio overview, audiobook shortcuts
//   Voice  – TTS engine switch (natural ⇄ device), reading language, voice per language with preview, tone, pitch
//   Sound  – background textures (rain, forest, fire …) with their own volumes
import React, { useEffect, useState } from 'react';
import { Check, Clock, FastForward, Gauge, Headphones, Languages, Library, ListMusic, Mic, Pause, Play, Plus, Rewind, Sparkles, Users, Volume2, Waves, X } from 'lucide-react';
import { api } from '../../api/client';
import { useApp } from '../../context/AppContext';
import { SOUND_LAYERS } from '../../lib/ambient';
import { formatClock } from '../../lib/format';
import { loadVoices, pickVoice, speak, speechSupported } from '../../lib/speech';
import TonePicker from '../audio/TonePicker';

const SLEEP = [0, 15, 30, 45, 60];
const STUDIO = [['player', 'Player', Headphones], ['queue', 'Queue', ListMusic], ['saved', 'Albums', Library], ['playlists', 'Playlists', ListMusic], ['generate', 'Make audiobook', Plus], ['collab', 'Collab studio', Users]];
const TABS = [['play', 'Play', Play], ['voice', 'Voice', Mic], ['sound', 'Sound', Waves]];

export default function ListenOptions({
  languageControl, narrator, listen, startListening, mix, setMix, sleep = 0, setSleep, nv, chapterLang = 'en',
  onOverview, onStudio, onGenerate, onClose, floating = true,
}) {
  const { prefs, setPrefs, notify } = useApp();
  const au = prefs.audio;
  const [tab, setTab] = useState('play');
  const [, tick] = useState(0);
  const [devices, setDevices] = useState([]);
  const [voiceLang, setVoiceLang] = useState(chapterLang);
  const [testing, setTesting] = useState(false);
  const naturalAvailable = !!nv?.available;
  const natural = naturalAvailable && au.engine !== 'device';
  const level = (id) => mix[id] || 0;
  const active = SOUND_LAYERS.filter((l) => level(l.id)).length;
  const loaded = narrator.script.length > 0;

  useEffect(() => { loadVoices().then(setDevices); }, []);
  useEffect(() => {
    if (!listen?.playing) return undefined;
    const t = setInterval(() => tick((n) => n + 1), 500);
    return () => clearInterval(t);
  }, [listen?.playing]);

  const langs = (nv?.languages || []).filter((l) => l.has_voice);
  const lang = langs.find((l) => l.code === voiceLang) || langs.find((l) => l.code === 'en') || langs[0];
  const chosenVoice = lang ? (lang.code === 'en' ? au.naturalVoice : (au.langVoices?.[lang.code] || lang.voices[0]?.id)) : '';
  const pickNatural = (id) => {
    setPrefs({ audio: lang.code === 'en' ? { naturalVoice: id } : { langVoices: { ...au.langVoices, [lang.code]: id } } });
    notify('Voice changes from the next sentence', 'info');
  };
  const setEngine = (engine) => { setPrefs({ audio: { engine } }); notify(engine === 'device' ? 'Using your device’s own voices — works offline' : 'Using natural voices', 'info'); };

  const hear = async () => {
    setTesting(true);
    try {
      if (!natural) { speak(lang?.sample || 'This is how ReadVibe will read to you.', { rate: au.rate, voice: pickVoice(devices, au.voice, au.tone) }); setTimeout(() => setTesting(false), 1800); return; }
      const r = await api.tts.synthesize(lang?.sample || 'This is how ReadVibe will read to you.', chosenVoice);
      const a = new Audio(`data:${r.mime};base64,${r.audio}`);
      a.playbackRate = au.rate; a.onended = () => setTesting(false);
      await a.play();
    } catch { setTesting(false); notify('Could not play a preview', 'error'); }
  };

  const toggle = () => (loaded ? narrator.toggle() : startListening?.());
  const rate = au.rate;
  const Switchy = ({ on, onChange, label, hint }) => (
    <label className="lo-switch"><span><b>{label}</b>{hint && <small>{hint}</small>}</span>
      <input type="checkbox" role="switch" checked={!!on} onChange={(e) => onChange(e.target.checked)} /></label>
  );

  return (
    <section className={`listen-opts ${floating ? 'floating' : ''}`} role="dialog" aria-label="Audio controls">
      <header>
        <strong><Headphones size={16} /> Audio</strong>
        {onClose && <button className="icon-ghost sm" onClick={onClose} aria-label="Close audio controls"><X size={15} /></button>}
      </header>
      <div className="lo-tabs" role="tablist">
        {TABS.map(([id, label, Icon]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? 'on' : ''} onClick={() => setTab(id)}>
            <Icon size={13} /> {label}{id === 'sound' && active > 0 ? <i>{active}</i> : null}
          </button>
        ))}
      </div>

      {tab === 'play' && (
        <>
          <div className="lo-transport">
            <button onClick={() => narrator.skip(-10)} disabled={!loaded} aria-label="Back 10 seconds"><Rewind size={20} fill="currentColor" /></button>
            <button className="lo-play" onClick={toggle} aria-label={listen?.playing ? 'Pause' : 'Play'}>{listen?.playing ? <Pause size={24} fill="currentColor" /> : <Play size={24} fill="currentColor" />}</button>
            <button onClick={() => narrator.skip(30)} disabled={!loaded} aria-label="Forward 30 seconds"><FastForward size={20} fill="currentColor" /></button>
            <span className="lo-time">{loaded ? `${formatClock(narrator.elapsedSeconds)} / ${formatClock(narrator.totalSeconds)}` : 'Not started'}</span>
          </div>
          <div className="lo-block">
            <div className="lo-label"><Gauge size={14} /> Speed <small>{rate}×</small></div>
            <input className="lo-range" type="range" min={0.5} max={3} step={0.25} value={rate} aria-label="Reading speed"
              onChange={(e) => { const r = +e.target.value; setPrefs({ audio: { rate: r } }); narrator.setRate(r); }} />
          </div>
          {setSleep && (
            <div className="lo-block">
              <div className="lo-label"><Clock size={14} /> Sleep timer</div>
              <div className="lo-chips" role="radiogroup" aria-label="Sleep timer">
                {SLEEP.map((m) => <button key={m} role="radio" aria-checked={sleep === m} className={`lo-chip ${sleep === m ? 'on' : ''}`} onClick={() => setSleep(m)}>{m ? `${m} min` : 'Off'}</button>)}
              </div>
            </div>
          )}
          <Switchy on={au.autoRead} onChange={(v) => setPrefs({ audio: { autoRead: v } })} label="Read aloud automatically" hint="Start as soon as a book opens" />
          <Switchy on={au.autoAdvance} onChange={(v) => setPrefs({ audio: { autoAdvance: v } })} label="Continue to the next chapter" />
          <div className="lo-label"><Library size={14} /> Audio Studio <small>opens here, your book stays open</small></div>
          <div className="lo-actions">
            {onOverview && <button onClick={onOverview}><Sparkles size={14} /> Audio overview</button>}
            {onStudio && STUDIO.map(([id, label, Icon]) => <button key={id} onClick={() => onStudio(id)}><Icon size={14} /> {label}</button>)}
          </div>
        </>
      )}

      {tab === 'voice' && (
        <>
          <div className="lo-block">
            <div className="lo-label"><Volume2 size={14} /> Speech engine <small>{natural ? 'neural, human-like' : speechSupported ? 'on-device, works offline' : 'unavailable'}</small></div>
            <div className="lo-seg" role="radiogroup" aria-label="Speech engine">
              <button role="radio" aria-checked={natural} className={natural ? 'on' : ''} disabled={!naturalAvailable} onClick={() => setEngine('natural')}>Natural</button>
              <button role="radio" aria-checked={!natural} className={!natural ? 'on' : ''} disabled={!speechSupported} onClick={() => setEngine('device')}>This device</button>
            </div>
            {!naturalAvailable && <small className="lo-note">Natural voices need the server; using your device’s voices.</small>}
          </div>
          <div className="lo-block">
            <div className="lo-label"><Languages size={14} /> Read in <small>page, voice and transcript</small></div>
            <div className="lo-lang">{languageControl}</div>
          </div>
          <div className="lo-block">
            <div className="lo-label"><Mic size={14} /> Voice</div>
            {natural && lang ? (
              <div className="lo-voice">
                <select value={lang.code} onChange={(e) => setVoiceLang(e.target.value)} aria-label="Voice language">
                  {langs.map((l) => <option key={l.code} value={l.code}>{l.native === l.name ? l.name : `${l.native} · ${l.name}`}</option>)}
                </select>
                <select value={chosenVoice} onChange={(e) => pickNatural(e.target.value)} aria-label={`${lang.name} voice`}>
                  {(lang.voices || []).map((v) => <option key={v.id} value={v.id}>{v.name} · {v.gender}</option>)}
                </select>
              </div>
            ) : (
              <select className="lo-select" value={au.voice} onChange={(e) => setPrefs({ audio: { voice: e.target.value } })} aria-label="Device voice">
                <option value="">Automatic (best for tone)</option>
                {devices.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}
              </select>
            )}
            <button className="lo-hear" onClick={hear} disabled={testing}>{testing ? <Check size={13} /> : <Play size={13} />} {testing ? 'Playing…' : 'Hear this voice'}</button>
          </div>
          <div className="lo-block">
            <div className="lo-label"><Mic size={14} /> Tone &amp; pitch</div>
            <TonePicker compact tone={au.narrationTone || 'natural'} pitch={au.pitch || 0}
              onTone={(v) => { setPrefs({ audio: { narrationTone: v } }); notify('Tone changes from the next sentence', 'info'); }}
              onPitch={(v) => setPrefs({ audio: { pitch: v } })} />
          </div>
          <div className="lo-block">
            <div className="lo-label"><Headphones size={14} /> Audiobook style <small>for new audiobooks</small></div>
            <div className="lo-seg" role="radiogroup" aria-label="Audiobook style">
              {['Regular', 'Humor', 'Tough'].map((t) => <button key={t} role="radio" aria-checked={au.tone === t} className={au.tone === t ? 'on' : ''} onClick={() => setPrefs({ audio: { tone: t } })}>{t}</button>)}
            </div>
          </div>
        </>
      )}

      {tab === 'sound' && (
        <div className="lo-block">
          <div className="lo-label"><Waves size={14} /> Textures <small>{active ? `${active} playing` : 'background sound'}</small></div>
          <div className="lo-textures">
            {SOUND_LAYERS.map((l) => (
              <div key={l.id} className={`lo-texture ${level(l.id) ? 'on' : ''}`}>
                <button onClick={() => setMix({ ...mix, [l.id]: level(l.id) ? 0 : 55 })} aria-pressed={!!level(l.id)}><span aria-hidden="true">{l.emoji}</span> {l.label}</button>
                {level(l.id) > 0 && <input type="range" min={5} max={100} value={level(l.id)} onChange={(e) => setMix({ ...mix, [l.id]: +e.target.value })} aria-label={`${l.label} volume`} />}
              </div>
            ))}
          </div>
          {active > 0 && <button className="lo-hear" onClick={() => setMix({})}>Turn all off</button>}
        </div>
      )}
    </section>
  );
}
