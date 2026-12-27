// ─── Where the links in account emails lead: choose a new password, or confirm an address ─────────────────
import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Eye, EyeOff, Loader2 } from 'lucide-react';
import { useApp } from '../context/AppContext';
import { api } from '../api/client';
import { Field } from '../components/ui';
import { StrengthMeter } from './LoginPage';

/** The token sits after the "#", so it never reaches a server log. It is taken out of the address bar at once. */
function takeToken() {
  const token = new URLSearchParams(window.location.hash.slice(1)).get('token') || '';
  if (token) window.history.replaceState(window.history.state, '', window.location.pathname);
  return token;
}

const Card = ({ eyebrow, title, children }) => (
  <div className="auth-page link-page"><section className="auth-panel"><div className="auth-card">
    <div className="eyebrow">{eyebrow}</div><h2>{title}</h2>{children}
  </div></section></div>
);

function Reset({ token }) {
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(token ? '' : 'This link is incomplete. Open it again from the email, or ask for a new one.');
  const [done, setDone] = useState('');
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try { setDone((await api.auth.resetPassword(token, password)).email); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };
  if (done) {
    return (
      <Card eyebrow="ALL SET" title="Your password is changed">
        <p className="muted">Every device was signed out. Sign in as <strong>{done}</strong> with your new password.</p>
        <Link className="primary-button full-width" to="/login">Sign in</Link>
      </Card>
    );
  }
  return (
    <Card eyebrow="RESET PASSWORD" title="Choose a new password">
      <form className="stack" onSubmit={submit} noValidate>
        <Field label="New password" hint="At least 10 characters — a few random words works well">
          <div className="input-with-btn">
            <input className="input" type={show ? 'text' : 'password'} autoComplete="new-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
            <button type="button" className="icon-ghost sm" onClick={() => setShow((s) => !s)} aria-label={show ? 'Hide password' : 'Show password'}>{show ? <EyeOff size={15} /> : <Eye size={15} />}</button>
          </div>
        </Field>
        {password && <StrengthMeter password={password} />}
        {error && <div className="form-error" role="alert">{error}</div>}
        <button className="primary-button full-width" disabled={busy || !token || password.length < 10}>{busy && <Loader2 size={15} className="spin" />} Change password</button>
      </form>
      <Link className="text-button" to="/login">Back to sign in</Link>
    </Card>
  );
}

function Verify({ token }) {
  const { user, setUser } = useApp();
  const [state, setState] = useState(token ? { busy: true } : { error: 'This link is incomplete. Open it again from the email.' });
  const started = useRef(false); // the link works once: never send it twice
  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    api.auth.verifyEmail(token).then((r) => setState({ email: r.email }), (err) => setState({ error: err.message }));
  }, [token]);
  useEffect(() => {
    if (state.email && user && user.email === state.email && !user.email_verified) setUser({ ...user, email_verified: true });
  }, [state.email, user, setUser]);
  return (
    <Card eyebrow="YOUR EMAIL" title={state.email ? 'Email confirmed' : state.error ? 'That didn’t work' : 'Confirming…'}>
      {state.busy && <p className="muted"><Loader2 size={14} className="spin" /> One moment.</p>}
      {state.email && <p className="muted">Thank you. <strong>{state.email}</strong> is confirmed.</p>}
      {state.error && <p className="form-error" role="alert">{state.error}</p>}
      {state.error && <p className="muted">You can send a new link from Settings → Account.</p>}
      {!state.busy && <Link className="primary-button full-width" to="/">Open ReadVibe</Link>}
    </Card>
  );
}

export default function AccountLinkPage({ kind }) {
  const [token] = useState(takeToken);
  return kind === 'reset' ? <Reset token={token} /> : <Verify token={token} />;
}
