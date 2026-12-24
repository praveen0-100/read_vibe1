// Welcome tour for a fresh account, plus a one-time guide the first time each feature is opened.
import React, { useCallback, useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight, Check, HelpCircle, X } from 'lucide-react';
import { useApp } from '../../context/AppContext';
import Illustration from '../art/Illustration';
import { TOUR, guideFor, loadSeen, saveSeen } from '../../lib/featureGuides';

export default function Coach() {
  const { user, setUploadOpen } = useApp();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const uid = user?.id;
  const [seen, setSeen] = useState(() => loadSeen(uid));
  const [tour, setTour] = useState(null); // step index while the tour is open
  const [tip, setTip] = useState(null); // guide being shown
  const [ready, setReady] = useState(false);

  useEffect(() => { setSeen(loadSeen(uid)); }, [uid]);
  useEffect(() => {
    const again = () => { setSeen(loadSeen(uid)); setTip(null); setTour(null); };
    window.addEventListener('rv:tips-reset', again);
    return () => window.removeEventListener('rv:tips-reset', again);
  }, [uid]);

  // A tip waits while a window is open, so the two never lie on top of each other.
  const [covered, setCovered] = useState(false);
  useEffect(() => {
    if (!tip) return undefined;
    const look = () => setCovered(!!document.querySelector('[role="dialog"]:not(.coach-modal)'));
    look();
    const mo = new MutationObserver(look);
    mo.observe(document.body, { childList: true, subtree: true });
    return () => mo.disconnect();
  }, [tip]);

  const mark = useCallback((k) => setSeen((s) => { const n = { ...s, [k]: 1 }; saveSeen(uid, n); return n; }), [uid]);

  // Give a page a moment to settle before anything appears on top of it.
  useEffect(() => { setReady(false); const t = setTimeout(() => setReady(true), 900); return () => clearTimeout(t); }, [pathname]);

  const guide = guideFor(pathname);
  useEffect(() => {
    if (!uid || !ready || tour !== null) return;
    if (!seen.tour && pathname === '/') { setTour(0); return; }
    if (guide && seen.tour && !seen[guide.key] && !seen.all) setTip(guide);
    else if (!guide) setTip(null);
  }, [uid, ready, pathname, seen, guide, tour]);

  // "?" re-opens the guide for the current page.
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== '?' || /input|textarea|select/i.test(e.target.tagName) || e.target.isContentEditable) return;
      if (guide) setTip(guide); else setTour(0);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [guide]);

  const closeTour = (go) => { mark('tour'); setTour(null); if (go === 'upload') setUploadOpen(true); if (go === 'discover') navigate('/discover'); };
  const closeTip = () => { if (tip) mark(tip.key); setTip(null); };

  if (!uid) return null;
  const step = tour !== null ? TOUR[tour] : null;
  return createPortal(
    <>
      {step && (
        <div className="coach-scrim" role="presentation">
          <div className="coach-modal" role="dialog" aria-modal="true" aria-label="Welcome tour">
            <button className="coach-x" onClick={() => closeTour()} aria-label="Skip the tour"><X size={16} /></button>
            <Illustration scene={step.scene} size={170} className="coach-art" />
            <span className="eyebrow">STEP {tour + 1} OF {TOUR.length}</span>
            <h2>{step.title}</h2>
            <p>{step.text}</p>
            <ul>{step.bullets.map((b) => <li key={b}><Check size={14} />{b}</li>)}</ul>
            <div className="coach-dots" aria-hidden="true">{TOUR.map((_, i) => <i key={i} className={i === tour ? 'on' : ''} />)}</div>
            <div className="coach-actions">
              {tour < TOUR.length - 1 ? (
                <>
                  <button className="ghost-button" onClick={() => closeTour()}>Skip</button>
                  <button className="primary-button" onClick={() => setTour(tour + 1)}>Next <ArrowRight size={15} /></button>
                </>
              ) : (
                <>
                  <button className="ghost-button" onClick={() => closeTour('discover')}>Explore Discover</button>
                  <button className="primary-button" onClick={() => closeTour('upload')}>Upload a document</button>
                </>
              )}
            </div>
          </div>
        </div>
      )}
      {!step && tip && !covered && (
        <aside className={`coach-tip ${pathname.startsWith('/read') ? 'in-read' : ''}`} role="note" aria-label={`How to use ${tip.title}`}>
          <header><HelpCircle size={16} /><strong>{tip.title}</strong><button onClick={closeTip} aria-label="Close tip"><X size={15} /></button></header>
          <ul>{tip.bullets.map((b) => <li key={b}>{b}</li>)}</ul>
          <footer>
            <button className="link-button" onClick={() => { mark('all'); setTip(null); }}>Hide all tips</button>
            <button className="primary-button sm" onClick={closeTip}>Got it</button>
          </footer>
        </aside>
      )}
    </>,
    document.body,
  );
}
