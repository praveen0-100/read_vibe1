// Tap a word (or select a phrase): its translation, the sentence it came from, and one tap to keep it as a flashcard.
import React, { useEffect, useRef, useState } from 'react';
import { Check, GalleryHorizontalEnd, Loader2, Volume2, X } from 'lucide-react';
import { api } from '../../api/client';
import { translateTexts } from '../../lib/translateClient';
import { loadVoices, pickVoiceForLang, speak, speechSupported } from '../../lib/speech';
import { speechTag } from '../../lib/languages';

function Say({ text, lang, neuralFor, notify }) {
  const [busy, setBusy] = useState(false);
  const audio = useRef(null);
  useEffect(() => () => { audio.current?.pause(); if (speechSupported) window.speechSynthesis.cancel(); }, []);
  const play = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const neural = neuralFor(lang);
      if (neural) {
        const clip = await neural.synth(text.slice(0, 600), neural.voice);
        audio.current?.pause();
        audio.current = new Audio(`data:${clip.mime};base64,${clip.audio}`);
        await audio.current.play();
        return;
      }
      const voice = pickVoiceForLang(await loadVoices(), lang);
      if (voice) speak(text, { voice, lang: speechTag(lang), rate: 0.9 });
      else notify('This device has no voice for that language. Turn on natural voices in Settings.', 'warning');
    } catch (err) {
      notify(err.message || 'The voice is unavailable right now', 'error');
    } finally { setBusy(false); }
  };
  return <button className="tr-say" onClick={play} aria-label={`Hear ${text.slice(0, 40)}`}>{busy ? <Loader2 size={16} className="spin" /> : <Volume2 size={16} />}</button>;
}

/** `item`: {text, sentence, from, to, paragraph} */
export default function TranslateSheet({ item, docId, chapterIndex, languages = [], neuralFor, notify, onClose }) {
  const { text, sentence, from, to, paragraph } = item;
  const [result, setResult] = useState(null);
  const [failed, setFailed] = useState(false);
  const [saved, setSaved] = useState(null); // null | 'saving' | 'saved'
  const [attempt, setAttempt] = useState(0);
  const ref = useRef(null);
  const withSentence = sentence && sentence !== text;
  const name = (code) => languages.find((l) => l.code === code)?.name || code;

  useEffect(() => {
    const ctl = new AbortController();
    setResult(null); setFailed(false); setSaved(null);
    translateTexts(withSentence ? [text, sentence] : [text], to, from, { signal: ctl.signal }).then(({ out }) => {
      if (ctl.signal.aborted) return;
      if (out[0]) setResult({ text: out[0], sentence: out[1] || null }); else setFailed(true);
    }).catch(() => { if (!ctl.signal.aborted) setFailed(true); });
    return () => ctl.abort();
  }, [text, sentence, from, to, attempt]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const before = document.activeElement;
    ref.current?.focus();
    return () => before?.focus?.({ preventScroll: true });
  }, []);

  const save = async () => {
    setSaved('saving');
    try {
      const back = [result.text, withSentence && [sentence, result.sentence].filter(Boolean).join('\n')].filter(Boolean).join('\n\n');
      const card = await api.study.create({ front: text, back, document_id: docId, word: true, chapter_index: chapterIndex, paragraph_index: paragraph });
      setSaved('saved');
      notify(card.existing ? 'You already have a card for this word' : 'Saved to your flashcards', 'success');
    } catch (err) { setSaved(null); notify(err.message, 'error'); }
  };

  return (
    <div className="lookup-backdrop" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="lookup-sheet tr-sheet" role="dialog" aria-modal="true" aria-label="Translation" ref={ref} tabIndex={-1} onKeyDown={(e) => e.key === 'Escape' && onClose()}>
        <header>
          <small className="tr-pair">{name(from)} → {name(to)}</small>
          <button onClick={onClose} aria-label="Close"><X size={17} /></button>
        </header>
        <div className="lk-body tr-body">
          <div className="tr-line"><strong lang={from}>{text}</strong><Say text={text} lang={from} neuralFor={neuralFor} notify={notify} /></div>
          {!result && !failed && <p className="muted" role="status"><Loader2 size={14} className="spin" /> Translating…</p>}
          {failed && <p className="field-error">This could not be translated right now. <button className="text-button" onClick={() => setAttempt((n) => n + 1)}>Try again</button></p>}
          {result && (
            <>
              <div className="tr-line tr-main"><strong lang={to}>{result.text}</strong><Say text={result.text} lang={to} neuralFor={neuralFor} notify={notify} /></div>
              {withSentence && <blockquote><p lang={from}>{sentence}</p>{result.sentence && <p lang={to}>{result.sentence}</p>}</blockquote>}
              {text.length <= 200 && (
                <button className="primary-button" onClick={save} disabled={!!saved}>
                  {saved === 'saved' ? <><Check size={15} /> In your flashcards</> : <><GalleryHorizontalEnd size={15} /> Save as flashcard</>}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
