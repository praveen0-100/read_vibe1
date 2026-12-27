// ─── Sign in / sign up ────────────────────────────────────────────────────────
import React, { useEffect, useState } from 'react';
import Illustration from '../components/art/Illustration';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight, AudioLines, BookOpen, Brain, Eye, EyeOff, Loader2, Moon, Sparkles } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { api, isWaking, onWaking } from '../api/client';
import { useQuery } from '../hooks/useAsync';
import { Field } from '../components/ui';
import GoogleSignIn from '../components/auth/GoogleSignIn';

const FEATURES = [
  { icon: BookOpen, title: 'Reader, Zen & Vibe modes', text: 'Switch atmospheres without losing your place.' },
  { icon: Sparkles, title: 'An AI companion grounded in your text', text: 'Summaries, explanations, mind maps, quizzes.' },
  { icon: AudioLines, title: 'Multi-tone audiobooks', text: 'Humor, tough or regular narration — or record together.' },
  { icon: Brain, title: 'Research Studio', text: 'Discover papers, draft sections, export with citations.' },
];

/** A hint, not a gate: the server enforces the real rules. Length counts most; variety helps short passwords. */
export function passwordStrength(pw) {
  if (!pw) return { score: 0, label: '' };
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  const unique = new Set(pw.toLowerCase()).size;
  let points = Math.min(pw.length, 24) * 4 + kinds * 6 + Math.min(unique, 12) * 2;
  if (pw.length < 10) points = Math.min(points, 40);
  if (unique <= 3) points = Math.min(points, 20);
  const score = points >= 110 ? 4 : points >= 90 ? 3 : points >= 60 ? 2 : points >= 30 ? 1 : 0;
  return { score, label: pw.length < 10 ? `${10 - pw.length} more character${10 - pw.length === 1 ? '' : 's'} needed` : ['Weak', 'Fair', 'Good', 'Strong', 'Excellent'][score] };
}

export function StrengthMeter({ password }) {
  const { score, label } = passwordStrength(password);
  return (
    <div className="pw-meter" data-score={score} role="status" aria-live="polite">
      <div className="pw-bars">{[0, 1, 2, 3].map((i) => <span key={i} className={i < score ? 'on' : ''} />)}</div>
      <small>{label}</small>
    </div>
  );
}

export default function LoginPage() {
  const { auth, notify, prefs } = useApp();
  const navigate = useNavigate();
  const location = useLocation();
  const [mode, setMode] = useState('login');
  const [form, setForm] = useState({ name: '', email: '', password: '' });
  const [showPw, setShowPw] = useState(false);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  const [mfa, setMfa] = useState(null); // { token } while the second factor is pending
  const [code, setCode] = useState('');
  const [sent, setSent] = useState(''); // the address a reset link was asked for
  const server = useQuery(() => api.auth.config(), []);
  const dest = location.state?.from?.pathname || '/';
  const [waking, setWaking] = useState(isWaking);
  useEffect(() => onWaking(setWaking), []);

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    setBusy('form');
    try {
      const user = mode === 'login'
        ? await auth.login(form.email.trim(), form.password)
        : await auth.register(form.name.trim(), form.email.trim(), form.password);
      if (user?.mfa) { setMfa({ token: user.token }); setCode(''); return; }
      notify(mode === 'login' ? `Welcome back, ${user.name.split(' ')[0]}` : `Welcome to ReadVibe, ${user.name.split(' ')[0]}!`);
      navigate(dest, { replace: true });
    } catch (err) {
      setError(err.status === 422 && typeof err.message === 'string' && !/^Request failed/.test(err.message) ? err.message : err.status === 422 ? 'Please check your details and try again.' : err.message);
    } finally {
      setBusy(null);
    }
  };

  const askReset = async (e) => {
    e.preventDefault();
    setError('');
    setBusy('reset');
    try {
      await api.auth.forgotPassword(form.email.trim());
      setSent(form.email.trim());
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };
  const go = (next) => { setMode(next); setError(''); setSent(''); };

  const submitCode = async (e) => {
    e.preventDefault();
    setError('');
    setBusy('mfa');
    try {
      const user = await auth.completeMfa(mfa.token, code.trim());
      notify(`Welcome back, ${user.name.split(' ')[0]}`);
      navigate(dest, { replace: true });
    } catch (err) {
      setError(err.status === 401 && /expired/i.test(err.message) ? 'That sign-in expired. Please start again.' : err.message);
      if (err.status === 401 && /expired/i.test(err.message)) setMfa(null);
    } finally {
      setBusy(null);
    }
  };

  const google = async (credential) => {
    setError('');
    setBusy('google');
    try {
      const user = await auth.google(credential);
      if (user?.mfa) { setMfa({ token: user.token }); setCode(''); return; }
      notify(`Welcome, ${user.name.split(' ')[0]}`);
      navigate(dest, { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  const demo = async () => {
    setError('');
    setBusy('demo');
    try {
      await auth.demo();
      navigate(dest, { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="auth-page">
      <section className="auth-hero" aria-hidden="true">
        <div className="brand"><span className="brand-mark"><Sparkles size={14} /></span><span className="brand-name">read<em>vibe</em></span></div>
        <h1>Read beyond<br /><em>the page.</em></h1>
        <p>An AI-powered reading ecosystem that turns documents into immersive reading, personal audiobooks and research-ready knowledge.</p>
        <ul className="auth-features">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <li key={title}><span><Icon size={16} /></span><div><strong>{title}</strong><small>{text}</small></div></li>
          ))}
        </ul>
        <Illustration scene="reading" size={300} className="auth-art" />
        <div className="auth-glow" />
        <Moon className="auth-moon" size={120} strokeWidth={0.6} />
      </section>

      <section className="auth-panel">
        {mfa && (
          <form className="auth-card" onSubmit={submitCode} noValidate>
            <div className="eyebrow">TWO-STEP VERIFICATION</div>
            <h2>Enter your code</h2>
            <p className="muted">Open your authenticator app and enter the 6-digit code for ReadVibe — or use one of your recovery codes.</p>
            <Field label="Code"><input className="input" inputMode="numeric" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} placeholder="123 456" /></Field>
            {error && <p className="field-error" role="alert">{error}</p>}
            <button className="primary-button full-width" disabled={busy === 'mfa' || code.trim().length < 6}>{busy === 'mfa' ? 'Checking…' : 'Verify'}</button>
            <button type="button" className="text-button" onClick={() => { setMfa(null); setError(''); }}>Use a different account</button>
          </form>
        )}
        {mode === 'forgot' && (
          <form className="auth-card" onSubmit={askReset} noValidate>
            <div className="eyebrow">FORGOT PASSWORD</div>
            <h2>{sent ? 'Check your email' : 'Reset your password'}</h2>
            {server.data?.email_enabled === false ? (
              <p className="muted">This server can’t send emails yet, so it can’t email you a reset link.{server.data.google_enabled ? ' If your ReadVibe address is a Google account, go back and use the Google button: it opens the same account.' : ''}</p>
            ) : sent ? (
              <p className="muted">If <strong>{sent}</strong> has an account, a link is on its way. It works once, for 30 minutes. Nothing there? Look in your spam folder.</p>
            ) : (
              <>
                <p className="muted">Enter your email and we’ll send you a link to choose a new password.</p>
                <Field label="Email"><input className="input" type="email" autoComplete="email" autoFocus required value={form.email} onChange={set('email')} placeholder="you@example.com" /></Field>
                {error && <div className="form-error" role="alert">{error}</div>}
                <button className="primary-button full-width" disabled={!!busy || !form.email.trim()}>{busy === 'reset' && <Loader2 size={15} className="spin" />} Send the link</button>
              </>
            )}
            <button type="button" className="text-button" onClick={() => go('login')}>Back to sign in</button>
          </form>
        )}
        <form className="auth-card" onSubmit={submit} noValidate style={mfa || mode === 'forgot' ? { display: 'none' } : undefined}>
          <div className="eyebrow">{mode === 'login' ? 'WELCOME BACK' : 'CREATE YOUR SPACE'}</div>
          <h2>{mode === 'login' ? 'Sign in to ReadVibe' : 'Start reading with ReadVibe'}</h2>

          {mode === 'register' && (
            <Field label="Name"><input className="input" autoComplete="name" required value={form.name} onChange={set('name')} placeholder="Your name" /></Field>
          )}
          <Field label="Email"><input className="input" type="email" autoComplete="email" required value={form.email} onChange={set('email')} placeholder="you@example.com" /></Field>
          <Field label="Password" hint={mode === 'register' ? 'At least 10 characters — a few random words works well' : undefined}>
            <div className="input-with-btn">
              <input className="input" type={showPw ? 'text' : 'password'} autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                required minLength={mode === 'register' ? 10 : 1} value={form.password} onChange={set('password')} placeholder="••••••••" />
              <button type="button" className="icon-ghost sm" onClick={() => setShowPw((s) => !s)} aria-label={showPw ? 'Hide password' : 'Show password'}>
                {showPw ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
          </Field>
          {mode === 'login' && <button type="button" className="text-button auth-forgot" onClick={() => go('forgot')}>Forgot password?</button>}
          {mode === 'register' && form.password && <StrengthMeter password={form.password} />}

          {waking && (
            <div className="form-hint" role="status">
              <Loader2 size={13} className="spin" /> Waking the ReadVibe server — free hosting sleeps when idle. This can take up to half a minute, and your request will go through automatically.
            </div>
          )}
          {error && <div className="form-error" role="alert">{error}</div>}

          <button className="primary-button full-width" disabled={!!busy || !form.email || !form.password || (mode === 'register' && !form.name)}>
            {busy === 'form' ? <Loader2 size={15} className="spin" /> : null}
            {mode === 'login' ? 'Sign in' : 'Create account'} <ArrowRight size={15} />
          </button>

          <div className="auth-divider"><span>or</span></div>
          <GoogleSignIn theme={prefs.theme} disabled={!!busy} onCredential={google} onError={() => {}} />
          {busy === 'google' && <p className="google-hint"><Loader2 size={13} className="spin" /> Signing you in with Google…</p>}
          <button type="button" className="secondary-button full-width" onClick={demo} disabled={!!busy}>
            {busy === 'demo' ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} />} Explore the demo library
          </button>

          <p className="auth-switch">
            {mode === 'login' ? 'New to ReadVibe?' : 'Already have an account?'}{' '}
            <button type="button" onClick={() => go(mode === 'login' ? 'register' : 'login')}>
              {mode === 'login' ? 'Create an account' : 'Sign in'}
            </button>
          </p>
          <p className="auth-legal">By continuing you agree to our <Link to="/terms">Terms</Link> and <Link to="/privacy">Privacy Policy</Link>.</p>
        </form>
      </section>
    </div>
  );
}
