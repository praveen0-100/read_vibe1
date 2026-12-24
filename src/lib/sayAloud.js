// ─── Say one thing aloud ─────────────────────────────────────────────────────
// Every "Listen" button outside the book players (AI answers, lessons, dictionary, slide notes, previews) speaks through here, so it
// uses the same natural voice as the narrator. The device's own voice is only the fallback: natural voices switched off, or offline.
// Books and audiobooks are read by `Narrator` (lib/speech.js), which also follows the words.
import { api } from '../api/client';
import { detectLanguage, speechTag } from './languages';
import { createPlayer, unlockAudio } from './neuralVoice';
import { loadVoices, pickVoice, pickVoiceForLang, speak, speakable } from './speech';

const PART_MAX = 480; // a short first part starts sooner; the server takes 1500 at most
let audioPrefs = {};
let player = null; // one element for all, unlocked by the first tap, so later parts may play without one
let current = null; // {text, cancel}

export const configureSpeech = (audio) => { audioPrefs = audio || {}; };

/** Sentences packed into parts of at most `max` characters; a longer sentence is cut at a space. */
export function speechParts(text, max = PART_MAX) {
  const parts = [];
  let buf = '';
  const push = () => { if (buf.trim()) parts.push(buf.trim()); buf = ''; };
  for (let s of text.replace(/\s+/g, ' ').trim().split(/(?<=[.!?।॥۔…]["”’)]*)\s+/)) {
    if (buf && buf.length + s.length + 1 > max) push();
    while (s.length > max) { const at = s.lastIndexOf(' ', max); const cut = at > 0 ? at : max; parts.push(s.slice(0, cut).trim()); s = s.slice(cut).trim(); }
    buf = buf ? `${buf} ${s}` : s;
  }
  push();
  return parts;
}

/** What is left of Markdown once only the words matter. */
export const plainWords = (t) => (t || '').replace(/```[\s\S]*?```/g, ' ').replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/^\s*(?:#{1,6}|[-+]|\d+[.)])\s+/gm, '').replace(/[*_`>#|]/g, ' ');

export function stopAloud() {
  const c = current;
  current = null;
  c?.cancel();
}

// a book starting to play takes over from whatever a button was saying
if (typeof window !== 'undefined') window.addEventListener('rv:narrating', stopAloud);

/** Speak `text`; returns a function that stops it. `voice` is a natural voice id, `deviceVoice` a voice of this device. */
export function sayAloud(text, { rate = audioPrefs.rate || 1, lang, voice, emotion, deviceVoice, pitch = 1, onEnd } = {}) {
  stopAloud();
  const words = speakable(plainWords(text)).trim();
  if (!words) { onEnd?.(); return () => {}; }
  const code = lang || detectLanguage(words) || 'en';
  let live = true;
  let stopDevice = null;
  const me = { cancel: () => { live = false; stopDevice?.(); if (player) { player.onended = null; player.onerror = null; player.pause(); } } };
  current = me;
  const done = () => { if (!live) return; live = false; if (current === me) current = null; onEnd?.(); };
  const device = async (rest) => {
    const all = await loadVoices();
    if (!live) return;
    const v = code === 'en' ? deviceVoice || pickVoice(all, audioPrefs.voice, audioPrefs.tone) : pickVoiceForLang(all, code);
    if (!v) { done(); return; } // an English voice would only garble another language
    stopDevice = speak(rest, { rate, pitch, voice: v, lang: speechTag(code), onEnd: done });
  };
  if (audioPrefs.engine === 'device') { device(words); return () => { if (current === me) stopAloud(); }; }

  player ||= createPlayer();
  unlockAudio(player); // must happen inside the tap
  const id = voice || (code === 'en' ? audioPrefs.naturalVoice : audioPrefs.langVoices?.[code]) || 'edge:en-US-AvaMultilingualNeural'; // the server gives other languages a native voice
  const parts = speechParts(words);
  const fetched = [];
  const clip = (i) => { if (i < parts.length && !fetched[i]) { fetched[i] = api.tts.synthesize(parts[i], id, { emotion, language: code }); fetched[i].catch(() => {}); } return fetched[i]; };
  const play = async (i) => {
    if (!live) return;
    if (i >= parts.length) { done(); return; }
    try {
      const c = await clip(i);
      if (!live) return;
      player.onended = () => play(i + 1);
      player.onerror = () => live && device(parts.slice(i).join(' '));
      player.src = `data:${c.mime};base64,${c.audio}`;
      player.playbackRate = rate;
      await player.play();
      clip(i + 1);
    } catch { if (live) device(parts.slice(i).join(' ')); }
  };
  play(0);
  return () => { if (current === me) stopAloud(); };
}
