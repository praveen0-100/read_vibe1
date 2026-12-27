// ─── Settings ─────────────────────────────────────────────────────────────────
import React, { useEffect, useMemo, useState } from 'react';
import TonePicker from '../components/audio/TonePicker';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Accessibility, AudioLines, BookOpen, Check, Database, Download, HardDrive, HelpCircle, Keyboard, LogOut, Monitor, Moon, Palette,
  Play, Server, ShieldCheck, Sparkles, Sun, Trash2, User, Volume2, Zap,
  Mail, ScanText,
} from 'lucide-react';
import { api } from '../api/client';
import SecuritySettings from '../components/settings/SecuritySettings';
import { useApp } from '../context/AppContext';
import { useQuery } from '../hooks/useAsync';
import { formatBytes, initials, timeAgo } from '../lib/format';
import { offline } from '../lib/offline';
import { resetTips } from '../lib/featureGuides';
import { READER_TEMPLATES, READING_FONTS, resolveTheme } from '../lib/prefs';
import { SKINS, SKIN_GROUPS, resolveSkin } from '../lib/skins';
import { loadVoices, pickVoice, speak, speechSupported } from '../lib/speech';
import CompanionSettings from '../components/agent/CompanionSettings';
import HumanVoices from '../components/settings/HumanVoices';
import AIEngine from '../components/settings/AIEngine';
import { MoodGrid } from '../components/layout/MoodPicker';
import { Field, Segmented, Slider, Switch } from '../components/ui';

const SECTIONS = [
  { id: 'appearance', label: 'Appearance', icon: Palette },
  { id: 'reading', label: 'Reading', icon: BookOpen },
  { id: 'accessibility', label: 'Accessibility', icon: Accessibility },
  { id: 'ai', label: 'AI engine', icon: Zap },
  { id: 'companion', label: 'Companion', icon: Sparkles },
  { id: 'audio', label: 'Audio', icon: Volume2 },
  { id: 'vibe', label: 'Music & Vibe', icon: AudioLines },
  { id: 'storage', label: 'Storage & Offline', icon: HardDrive },
  { id: 'account', label: 'Account', icon: User },
  { id: 'security', label: 'Security', icon: ShieldCheck },
  { id: 'shortcuts', label: 'Shortcuts', icon: Keyboard },
];

function GoogleMark() {
  return (
    <svg width="13" height="13" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}

function Section({ title, description, children }) {
  return (
    <section className="setting-section">
      <div><h2>{title}</h2>{description && <p>{description}</p>}</div>
      <div className="setting-rows">{children}</div>
    </section>
  );
}

function SkinGrid() {
  const { prefs, setPrefs } = useApp();
  const dark = resolveTheme(prefs.theme) === 'dark';
  const current = resolveSkin(prefs.skin);
  return (
    <div className="skin-groups">
      {SKIN_GROUPS.map((g) => {
        const items = SKINS.filter((s) => s.group === g.id);
        if (!items.length) return null;
        return (
          <div key={g.id} className="skin-group">
            <h3>{g.label}</h3>
            <div className="skin-grid">
              {items.map((s) => {
                const [bg, surface, accent] = dark ? s.dark : s.light;
                return (
                  <button key={s.id} type="button" className={`skin-card ${current === s.id ? 'chosen' : ''}`} aria-pressed={current === s.id}
                    onClick={() => setPrefs({ skin: s.id })}>
                    <span className="skin-preview" style={{ background: bg }} aria-hidden="true">
                      <i style={{ background: surface }} /><b style={{ background: accent }} /><u style={{ background: accent }} />
                    </span>
                    <strong>{s.label}{current === s.id && <Check size={13} />}</strong>
                    <small>{s.blurb}</small>
                  </button>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Appearance() {
  const { prefs, setPrefs } = useApp();
  return (
    <>
      <Section title="Theme" description="Choose how ReadVibe looks. System follows your device.">
        <Segmented value={prefs.theme} onChange={(v) => setPrefs({ theme: v })} label="Theme"
          options={[{ value: 'light', label: 'Light', icon: Sun }, { value: 'dark', label: 'Dark', icon: Moon }, { value: 'system', label: 'System', icon: Monitor }]} />
      </Section>
      <Section title="Design style" description="A complete look for the whole app, from colour and type to buttons, cards and navigation. Every style works in light and dark.">
        <SkinGrid />
      </Section>
      <Section title="Mood" description="Pick how the app feels: colours, glow and surfaces all follow. Auto shifts with the time of day. Moods tint the ReadVibe style only.">
        <MoodGrid />
      </Section>
      <Section title="Accent colour" description="Used for buttons, progress and AI actions when the mood is Classic.">
        <div className="accent-picker">
          {['coral', 'violet', 'teal', 'gold'].map((a) => (
            <button key={a} className={`accent-swatch accent-${a} ${prefs.accent === a ? 'chosen' : ''}`} onClick={() => setPrefs({ accent: a })} aria-label={a} aria-pressed={prefs.accent === a}>
              {prefs.accent === a && <Check size={14} />}
            </button>
          ))}
        </div>
      </Section>
      <Section title="Interface size" description="Scales all interface text and controls.">
        <Slider label="UI scale" value={prefs.accessibility.uiScale} min={85} max={130} step={5} onChange={(v) => setPrefs({ accessibility: { uiScale: v } })} format={(v) => `${v}%`} />
      </Section>
    </>
  );
}

function Reading() {
  const { prefs, setPrefs } = useApp();
  const r = prefs.reading;
  const set = (p) => setPrefs({ reading: p });
  return (
    <>
      <Section title="Typeface" description="Serif, sans-serif and dyslexia-friendly options.">
        <div className="font-options">
          {Object.entries(READING_FONTS).map(([id, f]) => (
            <button key={id} className={`font-btn ${r.font === id ? 'chosen' : ''}`} style={{ fontFamily: f.css }} onClick={() => set({ font: id })} aria-pressed={r.font === id}>{f.label}</button>
          ))}
        </div>
      </Section>
      <Section title="Text layout">
        <Slider label="Font size" value={r.fontSize} min={13} max={30} onChange={(v) => set({ fontSize: v })} format={(v) => `${v}px`} />
        <Slider label="Line spacing" value={r.lineHeight} min={1.3} max={2.4} step={0.05} onChange={(v) => set({ lineHeight: v })} format={(v) => v.toFixed(2)} />
        <Slider label="Paragraph spacing" value={r.paragraphSpacing} min={0.4} max={2} step={0.1} onChange={(v) => set({ paragraphSpacing: v })} format={(v) => `${v.toFixed(1)}em`} />
        <Segmented size="sm" value={r.width} onChange={(v) => set({ width: v })} label="Reading width" options={[{ value: 'narrow', label: 'Narrow' }, { value: 'comfortable', label: 'Comfortable' }, { value: 'wide', label: 'Wide' }]} />
        <Segmented size="sm" value={r.align} onChange={(v) => set({ align: v })} label="Alignment" options={[{ value: 'left', label: 'Left' }, { value: 'justify', label: 'Justified' }]} />
      </Section>
      <Section title="Reader template">
        <Segmented size="sm" value={r.template} onChange={(v) => set({ template: v })} label="Reader, Zen and Vibe template" options={Object.entries(READER_TEMPLATES).map(([value, label]) => ({ value, label }))} />
      </Section>
      <Section title="Page colour">
        <Segmented size="sm" value={r.paper} onChange={(v) => set({ paper: v })} label="Page colour" options={[{ value: 'paper', label: 'Paper' }, { value: 'sepia', label: 'Sepia' }, { value: 'night', label: 'Night' }, { value: 'contrast', label: 'High contrast' }]} />
        <div className={`reading-preview swatch-${r.paper}`} style={{ fontFamily: READING_FONTS[r.font].css, fontSize: r.fontSize, lineHeight: r.lineHeight, textAlign: r.align }}>
          The challenge of reading well is to give one thing your whole attention. Good typography makes that easier.
        </div>
      </Section>
      <Section title="Page turning" description="A real curl you can grab by the corner — on phones always, on wide screens when switched on.">
        <Segmented size="sm" value={r.pageTurn || 'flip'} onChange={(v) => set({ pageTurn: v })} label="Page turn style" options={[{ value: 'flip', label: 'Page curl' }, { value: 'slide', label: 'Slide' }, { value: 'fade', label: 'Fade' }, { value: 'none', label: 'None' }]} />
        <Segmented size="sm" value={r.turnSpeed || 'normal'} onChange={(v) => set({ turnSpeed: v })} label="Page turn speed" options={[{ value: 'fast', label: 'Quick' }, { value: 'normal', label: 'Natural' }, { value: 'slow', label: 'Leisurely' }]} />
        <Switch label="Paper sound" description="A soft swish as each page turns" checked={!!r.pageSound} onChange={(v) => set({ pageSound: v })} />
        <Switch label="Page by page on wide screens" description="Read like a book on desktop and tablet, with drag-to-curl, arrow keys and edge clicks" checked={!!r.pagedDesktop} onChange={(v) => set({ pagedDesktop: v })} />
      </Section>
      <Section title="Reading aids">
        <Switch label="Focus line" description="Dim surrounding paragraphs" checked={r.focusLine} onChange={(v) => set({ focusLine: v })} />
        <Switch label="Reading ruler" description="A guide band that follows the pointer" checked={r.ruler} onChange={(v) => set({ ruler: v })} />
      </Section>
    </>
  );
}

function AccessibilitySettings() {
  const { prefs, setPrefs } = useApp();
  const a = prefs.accessibility;
  return (
    <Section title="Accessibility" description="ReadVibe supports screen readers, keyboard navigation and these display options.">
      <Switch label="Dyslexia-friendly font" description="Use OpenDyslexic in the reader" checked={prefs.reading.font === 'dyslexic'} onChange={(v) => setPrefs({ reading: { font: v ? 'dyslexic' : 'serif' } })} />
      <Switch label="High contrast" description="Stronger text and border contrast everywhere" checked={a.highContrast} onChange={(v) => setPrefs({ accessibility: { highContrast: v } })} />
      <Switch label="Reduce motion" description="Static backgrounds in Zen and Vibe, no animated transitions" checked={a.reducedMotion} onChange={(v) => setPrefs({ accessibility: { reducedMotion: v } })} />
      <Switch label="Large touch targets" description="Bigger buttons for touch and motor accessibility" checked={a.largeTargets} onChange={(v) => setPrefs({ accessibility: { largeTargets: v } })} />
      <Slider label="Interface size" value={a.uiScale} min={85} max={130} step={5} onChange={(v) => setPrefs({ accessibility: { uiScale: v } })} format={(v) => `${v}%`} />
    </Section>
  );
}

function AudioSettings() {
  const { prefs, setPrefs } = useApp();
  const [voices, setVoices] = useState([]);
  const [neural, setNeural] = useState([]); // natural voices offered by the server
  const [testing, setTesting] = useState(false);
  const [langs, setLangs] = useState([]); // language catalogue: Tamil, Telugu, Malayalam, Kannada first
  useEffect(() => { loadVoices().then(setVoices); }, []);
  useEffect(() => { api.tts.languages().then(setLangs).catch(() => setLangs([])); }, []);
  useEffect(() => { api.tts.voices().then(setNeural).catch(() => setNeural([])); }, []);
  const au = prefs.audio;
  const natural = neural.length > 0 && au.engine !== 'device';
  const previewLang = async (l, voice) => {
    setTesting(true);
    try {
      const r = await api.tts.synthesize(l.sample, voice);
      const audio = new Audio(`data:${r.mime};base64,${r.audio}`);
      audio.playbackRate = au.rate;
      audio.onended = () => setTesting(false);
      await audio.play();
    } catch { setTesting(false); }
  };
  const test = async () => {
    const line = 'This is how ReadVibe will read to you.';
    if (!natural) { speak(line, { rate: au.rate, voice: pickVoice(voices, au.voice, au.tone) }); return; }
    setTesting(true);
    try {
      const r = await api.tts.synthesize(line, au.naturalVoice);
      const audio = new Audio(`data:${r.mime};base64,${r.audio}`);
      audio.playbackRate = au.rate;
      audio.onended = () => setTesting(false);
      await audio.play();
    } catch { setTesting(false); }
  };
  const L = prefs.languages || {};
  const langRow = (key, label, hint, autoLabel) => (
    <div className="voice-lang-row" key={key}>
      <span className="voice-lang-name"><b>{label}</b><small>{hint}</small></span>
      <select value={L[key] || 'auto'} aria-label={label} onChange={(e) => setPrefs({ languages: { [key]: e.target.value }, ...(key === 'overview' ? { audio: { overviewLang: e.target.value } } : {}) })}>
        {key !== 'overview' && <option value={key === 'ai' ? 'auto' : 'orig'}>{autoLabel}</option>}
        {langs.map((l) => <option key={l.code} value={l.code}>{l.native} — {l.name}</option>)}
      </select>
    </div>
  );
  return (
    <>
    <Section title="Languages" description="Each part of ReadVibe can use a different language — for example read in English, listen in Tamil, and ask the AI in Tamil.">
      <div className="voice-langs" role="group" aria-label="Language preferences">
        {langRow('reader', 'Reader display', 'Translate the page you read', 'Original language of the document')}
        {langRow('narration', 'Narration', 'Language audiobooks are spoken in', 'Original language of the document')}
        {langRow('ai', 'AI answers', 'Language the AI companion replies in', 'Match what I type')}
        {langRow('overview', 'Audio Overview', 'Opens with this language', '')}
      </div>
    </Section>
    <Section title="Narration defaults" description={natural ? 'Natural neural voices, like an audiobook narrator.' : speechSupported ? 'Uses your device’s speech engine — works offline.' : 'This browser has no speech engine; narration is unavailable.'}>
      {neural.length > 0 && (
        <Switch label="Natural voices" description="Human-sounding narration with real accents. Turn off to use your device’s own voices offline." checked={au.engine !== 'device'} onChange={(v) => setPrefs({ audio: { engine: v ? 'natural' : 'device' } })} />
      )}
      {natural && langs.length > 0 && (
        <div className="voice-langs" role="group" aria-label="Voices by language">
          <div className="voice-langs-head"><strong>Voices by language</strong><small>Documents are read in their own language automatically — Southern languages first.</small></div>
          {langs.filter((l) => l.has_voice).map((l) => {
            const options = neural.filter((v) => v.lang === l.code);
            const chosen = l.code === 'en' ? au.naturalVoice : (au.langVoices?.[l.code] || l.voices[0]?.id);
            return (
              <div key={l.code} className="voice-lang-row">
                <span className="voice-lang-name"><b lang={l.code}>{l.native}</b><small>{l.name}</small></span>
                <select value={chosen} aria-label={`${l.name} voice`}
                  onChange={(e) => setPrefs({ audio: l.code === 'en' ? { naturalVoice: e.target.value } : { langVoices: { ...au.langVoices, [l.code]: e.target.value } } })}>
                  {(options.length ? options : l.voices.map((v) => ({ ...v, id: v.id }))).map((v) => <option key={v.id} value={v.id}>{v.name} · {v.gender}</option>)}
                </select>
                <button className="secondary-button sm" onClick={() => previewLang(l, chosen)} disabled={testing} aria-label={`Preview ${l.name} voice`}><Play size={12} /></button>
              </div>
            );
          })}
        </div>
      )}
      {natural && <HumanVoices on={au.human !== false} onChange={(v) => setPrefs({ audio: { human: v } })} />}
      <Segmented size="sm" value={au.tone} onChange={(v) => setPrefs({ audio: { tone: v } })} label="Default tone" options={['Regular', 'Humor', 'Tough']} />
      <div className="voice-langs" role="group" aria-label="Narration tone">
        <div className="voice-langs-head"><strong>Narration tone</strong><small>How the narrator sounds while reading aloud. Applies to the page, the audiobook player and the audio overview.</small></div>
        <TonePicker tone={au.narrationTone || 'natural'} pitch={au.pitch || 0} busy={testing} onPreview={test}
          onTone={(v) => setPrefs({ audio: { narrationTone: v } })} onPitch={(v) => setPrefs({ audio: { pitch: v } })} />
      </div>
      <Switch label="Start reading aloud automatically" description="Open a book and the narrator begins at once — no need to touch the text. Pause any time." checked={!!au.autoRead} onChange={(v) => setPrefs({ audio: { autoRead: v } })} />
      <Slider label="Default speed" value={au.rate} min={0.5} max={3} step={0.25} onChange={(v) => setPrefs({ audio: { rate: v } })} format={(v) => `${v}×`} />
      {voices.length > 0 && !natural && (
        <label className="setting-line">Voice
          <select value={au.voice} onChange={(e) => setPrefs({ audio: { voice: e.target.value } })}>
            <option value="">Automatic (best for tone)</option>
            {voices.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}
          </select>
        </label>
      )}
      <label className="setting-line">Default sleep timer
        <select value={au.sleepTimer} onChange={(e) => setPrefs({ audio: { sleepTimer: +e.target.value } })}>
          {[0, 15, 30, 45, 60].map((m) => <option key={m} value={m}>{m ? `${m} min` : 'Off'}</option>)}
        </select>
      </label>
      <Switch label="Auto-play next chapter" checked={au.autoAdvance} onChange={(v) => setPrefs({ audio: { autoAdvance: v } })} />
      <button className="secondary-button" onClick={test} disabled={(!speechSupported && !natural) || testing}><Play size={13} /> {testing ? 'Playing…' : 'Test voice'}</button>
    </Section>
    </>
  );
}

function VibeSettings() {
  const { prefs, setPrefs } = useApp();
  return (
    <>
      <Section title="Zen defaults" description="Music volume and focus-session lengths.">
        <label className="setting-line">Focus length
          <select value={prefs.zen.focusMinutes} onChange={(e) => setPrefs({ zen: { focusMinutes: +e.target.value } })}>{[15, 20, 25, 30, 45, 50, 60].map((m) => <option key={m} value={m}>{m} min</option>)}</select>
        </label>
        <label className="setting-line">Break length
          <select value={prefs.zen.breakMinutes} onChange={(e) => setPrefs({ zen: { breakMinutes: +e.target.value } })}>{[3, 5, 10, 15].map((m) => <option key={m} value={m}>{m} min</option>)}</select>
        </label>
        <Slider label="Music volume" value={prefs.zen.volume} onChange={(v) => setPrefs({ zen: { volume: v } })} format={(v) => `${v}%`} />
      </Section>
      <Section title="Vibe Reader" description="Pick local music inside Vibe mode — files stay on your device. Streaming-service playlists can be connected by a deployment that registers an OAuth app.">
        <Slider label="Text contrast" value={prefs.vibe.contrast} min={50} max={100} onChange={(v) => setPrefs({ vibe: { contrast: v } })} format={(v) => `${v}%`} />
      </Section>
    </>
  );
}

function Storage() {
  const { notify, confirm, refreshData } = useApp();
  const [items, setItems] = useState(null);
  const [usage, setUsage] = useState(null);
  const load = () => {
    offline.list().then(setItems).catch(() => setItems([]));
    offline.usage().then(setUsage).catch(() => {});
  };
  useEffect(load, []);
  const remove = async (it) => {
    await offline.remove(it.id);
    api.documents.update(it.id, { offline: false }).catch(() => {});
    load();
    refreshData();
  };
  const clearAll = async () => {
    if (!(await confirm({ title: 'Remove all offline documents?', message: 'They stay in your library and can be downloaded again.', confirmLabel: 'Remove all', danger: true }))) return;
    await Promise.all((items || []).map((it) => api.documents.update(it.id, { offline: false }).catch(() => {})));
    await offline.clear();
    notify('Offline storage cleared');
    load();
    refreshData();
  };
  return (
    <Section title="Offline documents" description="Saved documents open without internet — including highlights and bookmarks.">
      <div className="storage-meter">
        <Database size={16} />
        <span>{usage ? `${usage.count} document${usage.count === 1 ? '' : 's'} · ${formatBytes(usage.bytes)}` : '…'}{usage?.quota ? ` of ${formatBytes(usage.quota)} available` : ''}</span>
      </div>
      {items?.length === 0 && <p className="muted small">Nothing saved yet. Use “Make available offline” in the library.</p>}
      <ul className="offline-list">
        {(items || []).map((it) => (
          <li key={it.id}>
            <span><strong>{it.document.title}</strong><small>{it.chapters.length} chapters · saved {timeAgo(it.savedAt)}</small></span>
            <button className="icon-ghost sm" onClick={() => remove(it)} aria-label={`Remove ${it.document.title}`}><Trash2 size={14} /></button>
          </li>
        ))}
      </ul>
      {items?.length > 0 && <button className="secondary-button danger-text" onClick={clearAll}><Trash2 size={13} /> Remove all offline copies</button>}
    </Section>
  );
}

function Account() {
  const { user, setUser, notify, confirm, auth } = useApp();
  const navigate = useNavigate();
  const [profile, setProfile] = useState({ name: user?.name || '', email: user?.email || '' });
  const [pw, setPw] = useState({ current: '', next: '' });
  const [proof, setProof] = useState({ password: '', code: '', email: '' }); // re-authentication for sensitive changes
  const [deleting, setDeleting] = useState(false);
  const emailChanging = profile.email.trim().toLowerCase() !== (user?.email || '').toLowerCase();
  const health = useQuery(() => api.health(), []);
  const [mailing, setMailing] = useState(false);
  const confirmEmail = async () => {
    setMailing(true);
    try { await api.auth.resendVerification(); notify(`We sent a link to ${user.email}`); }
    catch (err) { notify(err.message, 'error'); }
    finally { setMailing(false); }
  };
  const saveProfile = async (e) => {
    e.preventDefault();
    try {
      const sensitive = emailChanging ? { current_password: proof.password || undefined, code: proof.code || undefined } : {};
      setUser(await api.auth.update({ ...profile, ...sensitive }));
      setProof({ password: '', code: '', email: '' });
      notify(emailChanging ? 'Email changed. Your other devices were signed out.' : 'Profile updated');
    } catch (err) { notify(err.message, 'error'); }
  };
  const changePw = async (e) => {
    e.preventDefault();
    try {
      const r = await api.auth.changePassword(pw.current, pw.next);
      setPw({ current: '', next: '' });
      if (user?.has_password === false) setUser({ ...user, has_password: true });
      const out = r?.signed_out_other_devices || 0;
      notify(user?.has_password === false ? 'Password set — you can now also sign in with email' : `Password changed${out ? `. ${out} other device${out === 1 ? ' was' : 's were'} signed out.` : ''}`);
    } catch (err) { notify(err.message, 'error'); }
  };
  const deleteAccount = async () => {
    if (!(await confirm({ title: 'Delete your account?', message: 'All documents, notes, audiobooks and research projects will be permanently deleted. This cannot be undone.', confirmLabel: 'Continue', danger: true }))) return;
    try {
      await api.auth.deleteAccount({ password: proof.password, code: proof.code, confirm_email: proof.email });
      await offline.clear().catch(() => {});
      auth.logout();
      navigate('/login');
    } catch (err) { notify(err.message, 'error'); }
  };
  return (
    <>
      <Section title="Profile">
        <div className="profile-card">
          {user?.avatar_url ? <img className="avatar lg" src={user.avatar_url} alt="" referrerPolicy="no-referrer" /> : <span className="avatar lg">{initials(user?.name)}</span>}
          <div>
            <strong>{user?.name}</strong>
            <small>Member since {user?.created_at ? new Date(user.created_at).toLocaleDateString() : '—'}</small>
            {user?.google_linked && <span className="google-badge"><GoogleMark /> Connected to Google</span>}
          </div>
        </div>
        <form className="stack" onSubmit={saveProfile}>
          <Field label="Name"><input className="input" value={profile.name} onChange={(e) => setProfile({ ...profile, name: e.target.value })} /></Field>
          <Field label="Email"><input className="input" type="email" value={profile.email} onChange={(e) => setProfile({ ...profile, email: e.target.value })} /></Field>
          {!emailChanging && user?.email_verified === false && health.data?.email && (
            <p className="email-check"><span>This address isn’t confirmed yet. Confirming it means you can always reset your password.</span>
              <button type="button" className="secondary-button" disabled={mailing} onClick={confirmEmail}>{mailing ? 'Sending…' : 'Send the link'}</button></p>
          )}
          {emailChanging && (
            <div className="stack">
              <small className="muted">Changing your email needs your {user?.has_password === false ? 'sign-in' : 'password'} again{user?.two_factor ? ' and a code from your authenticator app' : ''}. Your other devices will be signed out.</small>
              {user?.has_password !== false && <Field label="Current password"><input className="input" type="password" autoComplete="current-password" value={proof.password} onChange={(e) => setProof({ ...proof, password: e.target.value })} /></Field>}
              {user?.two_factor && <Field label="Authenticator code"><input className="input" inputMode="numeric" autoComplete="one-time-code" value={proof.code} onChange={(e) => setProof({ ...proof, code: e.target.value })} /></Field>}
            </div>
          )}
          <button className="primary-button" disabled={!profile.name.trim() || (emailChanging && user?.has_password !== false && !proof.password)}>Save profile</button>
        </form>
      </Section>
      <Section title="Password" description={user?.has_password === false ? 'You sign in with Google. Add a password to also sign in with your email.' : undefined}>
        <form className="stack" onSubmit={changePw}>
          {user?.has_password !== false && (
            <Field label="Current password"><input className="input" type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field>
          )}
          <Field label="New password" hint="At least 10 characters. Changing it signs your other devices out."><input className="input" type="password" autoComplete="new-password" minLength={10} value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} /></Field>
          <button className="secondary-button" disabled={(user?.has_password !== false && !pw.current) || pw.next.length < 10}>
            {user?.has_password === false ? 'Set password' : 'Change password'}
          </button>
        </form>
      </Section>
      <Section title="Your data" description="Download everything ReadVibe stores about you, or delete your account.">
        <button className="secondary-button" onClick={() => api.auth.exportData().catch((e) => notify(e.message, 'error'))}><Download size={14} /> Export my data (.zip)</button>
        <button className="secondary-button" onClick={() => { auth.logout(); navigate('/login'); }}><LogOut size={14} /> Sign out</button>
        {!deleting && <button className="secondary-button danger-text" onClick={() => { setProof({ password: '', code: '', email: '' }); setDeleting(true); }}><Trash2 size={14} /> Delete account</button>}
        {deleting && (
          <div className="stack" role="group" aria-label="Confirm account deletion">
            <small className="muted">To delete your account, confirm it’s you.</small>
            {user?.has_password !== false
              ? <Field label="Password"><input className="input" type="password" autoComplete="current-password" value={proof.password} onChange={(e) => setProof({ ...proof, password: e.target.value })} /></Field>
              : <Field label="Type your email address"><input className="input" type="email" value={proof.email} onChange={(e) => setProof({ ...proof, email: e.target.value })} placeholder={user?.email} /></Field>}
            {user?.two_factor && <Field label="Authenticator code"><input className="input" inputMode="numeric" autoComplete="one-time-code" value={proof.code} onChange={(e) => setProof({ ...proof, code: e.target.value })} /></Field>}
            <div>
              <button className="secondary-button danger-text" disabled={(user?.has_password !== false ? !proof.password : !proof.email) || (user?.two_factor && proof.code.length < 6)} onClick={deleteAccount}><Trash2 size={14} /> Permanently delete</button>{' '}
              <button className="text-button" onClick={() => setDeleting(false)}>Cancel</button>
            </div>
          </div>
        )}
      </Section>
      <Section title="Tips and tour" description="Replay the welcome tour and the first-use guide for every feature.">
        <button className="secondary-button" onClick={() => { resetTips(user?.id); notify('Tips are back. Open Home to see the tour.'); }}><HelpCircle size={14} /> Show tips again</button>
      </Section>
      <Section title="Service status">
        <div className="status-grid">
          <span><Server size={14} /> API</span><strong className={health.data?.status === 'ok' ? 'ok' : 'bad'}>{health.data ? `${health.data.status} · v${health.data.version}` : health.error ? 'unreachable' : '…'}</strong>
          <span><AudioLines size={14} /> AI engine</span><strong>{health.data?.ai_provider === 'local' ? 'ReadVibe local engine' : health.data?.ai_provider || '…'}</strong>
          {health.data?.file_storage && <>
            <span><Database size={14} /> Uploaded files</span><strong>{health.data.file_storage === 'cloud' ? 'kept in cloud storage' : 'on the server’s own disk'}</strong>
            <span><Mail size={14} /> Email</span><strong>{health.data.email ? 'on' : 'not set up'}</strong>
            <span><ScanText size={14} /> Scanned PDFs</span><strong>{health.data.ocr ? 'readable' : 'not set up'}</strong>
          </>}
        </div>
      </Section>
    </>
  );
}

const SHORTCUTS = [
  ['Global', [['Ctrl/⌘ K or /', 'Search everything'], ['U', 'Upload a document'], ['A', 'Open the AI companion'], ['[', 'Collapse sidebar'], ['G then H/L/R/A/S/N', 'Go to Home, Library, Read, Audio, Research, Notebook']]],
  ['Reader', [['Ctrl/⌘ F', 'Search in document'], ['N / P', 'Next / previous section'], ['B', 'Bookmark this position'], ['M', 'Switch Reader → Zen → Vibe'], ['L', 'Read aloud'], ['T', 'Display settings'], ['A', 'AI companion'], ['Esc', 'Close popovers']]],
  ['Audio player', [['Space', 'Play / pause'], ['← / →', 'Back 10s / forward 30s']]],
];

export default function SettingsPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') || 'appearance';
  const views = { appearance: <Appearance />, ai: <AIEngine />, reading: <Reading />, accessibility: <AccessibilitySettings />, companion: <CompanionSettings />, audio: <AudioSettings />, vibe: <VibeSettings />, storage: <Storage />, account: <Account /> };
  return (
    <div className="page-shell settings-page">
      <header className="topbar"><div><div className="eyebrow">PREFERENCES</div><h1>Settings</h1></div></header>
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {SECTIONS.map(({ id, label, icon: Icon }) => (
            <button key={id} className={tab === id ? 'active' : ''} onClick={() => setParams({ tab: id })} aria-current={tab === id ? 'page' : undefined}><Icon size={16} /> {label}</button>
          ))}
        </nav>
        <div className="settings-content">
          {tab === 'security' ? <SecuritySettings /> : tab === 'shortcuts' ? (
            <Section title="Keyboard shortcuts" description="Shortcuts are ignored while typing in a text field.">
              {SHORTCUTS.map(([group, list]) => (
                <div key={group} className="shortcut-group">
                  <div className="eyebrow">{group}</div>
                  {list.map(([k, d]) => <div key={k} className="shortcut"><kbd>{k}</kbd><span>{d}</span></div>)}
                </div>
              ))}
            </Section>
          ) : views[tab] || views.appearance}
          <p className="fineprint">Preferences sync to your account and apply on every device.</p>
        </div>
      </div>
    </div>
  );
}
