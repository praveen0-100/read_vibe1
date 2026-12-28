// User preferences: defaults, persistence (localStorage for instant boot, server for sync).

import { DEFAULT_SKIN } from './skins';

export const DEFAULT_PREFS = {
  theme: 'dark', // dark | light | system
  skin: DEFAULT_SKIN, // whole-interface design style, see lib/skins.js
  skinV: 1, // bumps when the default design style changes, so a one-time migration can run
  accent: 'coral', // coral | violet | teal | gold (used by the Classic mood)
  mood: 'auto', // auto | classic | calm | focus | cozy | energize | ocean | bloom | night — see lib/mood.js
  reading: {
    font: 'sourcesans', // sourcesans | serif | literata | sans | lexend | hyperlegible | dyslexic
    fontSize: 17,
    lineHeight: 1.42,
    width: 'comfortable', // narrow | comfortable | wide
    paragraphSpacing: 1.1,
    letterSpacing: 0, // em, 0–0.12
    aboutBook: true, // show a short "About this book" card the first time a book is opened
    align: 'justify', // left | justify
    paper: 'white', // white | paper | sepia | night | contrast
    focusLine: false,
    ruler: false,
    brightnessOn: false, // in-app dimming, independent of the device brightness
    brightness: 100, // 30–100
    nightLight: false, // warm filter for evening reading
    pageTurn: 'flip', // flip | slide | fade | none (paged reader)
    turnSpeed: 'normal', // fast | normal | slow — how long a tapped page turn takes
    pageSound: false, // a soft paper swish when a page turns
    pagedDesktop: false, // read page by page (with the curl) on wide screens too, not only on phones
    styleV: 3, // bumps when the default page style changes, so a one-time migration can run
    template: 'graphite', // graphite | ink | forest | scenic, see READER_TEMPLATES
    bookStyle: 'textbook', // textbook | encyclopedia | classic | clean | storybook, see READING_STYLES
  },
  accessibility: {
    reducedMotion: false,
    highContrast: false,
    largeTargets: false,
    uiScale: 100,
  },
  audio: {
    rate: 1,
    tone: 'Regular',
    narrationTone: 'natural', // how the narrator sounds: natural | calm | warm | news | energetic | cheerful | dramatic | serious | whisper
    pitch: 0, // -10 … +10 Hz on top of the tone
    autoRead: false, // start reading aloud as soon as a book opens
    voice: '',
    engine: 'natural', // natural (neural voices from the server) | device (the browser's own voices)
    human: true, // let a human voice (Sarvam, Gemini, Orpheus) stand in for the free one when the server has one
    naturalVoice: 'edge:en-US-AvaMultilingualNeural',
    langVoices: {}, // chosen natural voice per language code, e.g. { ta: 'edge:ta-IN-ValluvarNeural' }
    overviewLang: 'ta', // language the Audio Overview opens with (Southern languages first)
    sleepTimer: 0,
    autoAdvance: true,
  },
  // Independent language choices (each 'auto' / 'orig' = follow the document or the language you type in)
  languages: { reader: 'orig', narration: 'orig', ai: 'auto', overview: 'ta' },
  zen: { preset: 'rainy_library', volume: 55, focusMinutes: 25, breakMinutes: 5, mix: { rain: 70 } },
  vibe: { preset: 'midnight', volume: 60, contrast: 85, intensity: 70, savedCombos: [] },
  notifications: { jobs: true, focusEnd: true },
};

const KEY = 'rv.prefs';

function deepMerge(base, patch) {
  if (!patch || typeof patch !== 'object') return base;
  const out = Array.isArray(base) ? [...base] : { ...base };
  for (const [k, v] of Object.entries(patch)) {
    out[k] = v && typeof v === 'object' && !Array.isArray(v) && base?.[k] && typeof base[k] === 'object'
      ? deepMerge(base[k], v)
      : v;
  }
  return out;
}

// The Encyclopedia page style (bold sans, justified, tight rhythm) became the default after some users had already
// saved a reading setup; apply it once to saved settings that predate `styleV` 2.
const ENCYCLOPEDIA = { styleV: 2, bookStyle: 'encyclopedia', font: 'sourcesans', fontSize: 17, lineHeight: 1.42, align: 'justify' };

// Version 3: the Reader moved to the Textbook page, once, for everyone; the other styles stay one tap away. What a reader set for their
// eyes is kept: night or high-contrast paper, a readability font, and a text size they changed themselves.
const toTextbook = (r) => {
  const { label, ...textbook } = READING_STYLES.textbook;
  const before = READING_STYLES[r.bookStyle] || READING_STYLES.encyclopedia;
  const next = { ...r, ...textbook, styleV: 3 };
  if (['night', 'contrast'].includes(r.paper)) next.paper = r.paper;
  if (['lexend', 'hyperlegible', 'dyslexic'].includes(r.font)) next.font = r.font;
  if (r.fontSize && r.fontSize !== before.fontSize) next.fontSize = r.fontSize;
  return next;
};

/** Upgrade a *stored* preferences object (localStorage or the server copy) — never a partial patch from the UI. */
export const upgradePrefs = (p) => upgradeReading(upgradeSkin(p));

// Every save writes the whole preferences object, so the old opening style ('default') is stored for people who never chose one.
// Move those to the new opening style once; a style picked by hand is kept, and so is 'default' when chosen after this (skinV is set by then).
const upgradeSkin = (p) => (p?.skin === 'default' && !(p.skinV >= 1) ? { ...p, skin: DEFAULT_SKIN, skinV: 1 } : p);

const upgradeReading = (p) => {
  if (!p?.reading || typeof p.reading !== 'object' || p.reading.styleV >= 3) return p;
  return { ...p, reading: toTextbook(p.reading.styleV >= 2 ? p.reading : { ...p.reading, ...ENCYCLOPEDIA }) };
};

export const mergePrefs = (...layers) => layers.reduce((acc, l) => deepMerge(acc, l), DEFAULT_PREFS);

export function loadLocalPrefs() {
  try {
    return mergePrefs(upgradePrefs(JSON.parse(localStorage.getItem(KEY) || '{}')));
  } catch {
    return DEFAULT_PREFS;
  }
}

export function saveLocalPrefs(prefs) {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch { /* storage unavailable */ }
}

export const READING_FONTS = {
  sourcesans: { label: 'Source Sans', css: "'Source Sans 3', 'Source Sans Pro', Helvetica, Arial, sans-serif" },
  serif: { label: 'Playfair', css: "'Playfair Display', Georgia, serif" },
  literata: { label: 'Literata', css: "'Literata', Georgia, serif" },
  sans: { label: 'DM Sans', css: "'DM Sans', system-ui, sans-serif" },
  lexend: { label: 'Lexend', css: "'Lexend', system-ui, sans-serif" },
  hyperlegible: { label: 'Hyperlegible', css: "'Atkinson Hyperlegible', system-ui, sans-serif" },
  baskerville: { label: 'Baskerville', css: "'Libre Baskerville', Georgia, serif" },
  jakarta: { label: 'Jakarta', css: "'Plus Jakarta Sans', system-ui, sans-serif" },
  dyslexic: { label: 'OpenDyslexic', css: "'OpenDyslexic', 'Lexend', system-ui, sans-serif" },
};

// One tap re-types the whole page. Clean = airy sans on white (minimal reader); Storybook = cream page, Baskerville serif, drop cap.
export const READING_STYLES = {
  textbook: { label: 'Textbook', bookStyle: 'textbook', font: 'sourcesans', fontSize: 17, lineHeight: 1.45, align: 'justify', paper: 'white', paragraphSpacing: 0.8 },
  encyclopedia: { label: 'Encyclopedia', bookStyle: 'encyclopedia', font: 'sourcesans', fontSize: 17, lineHeight: 1.42, align: 'justify', paragraphSpacing: 1.1 },
  classic: { label: 'Classic novel', bookStyle: 'classic', font: 'serif', fontSize: 18, lineHeight: 1.75, align: 'left', paragraphSpacing: 1.1 },
  clean: { label: 'Clean', bookStyle: 'clean', font: 'jakarta', fontSize: 17, lineHeight: 1.62, align: 'justify', paper: 'white', paragraphSpacing: 1.2 },
  storybook: { label: 'Storybook', bookStyle: 'storybook', font: 'baskerville', fontSize: 18, lineHeight: 1.8, align: 'left', paper: 'paper', paragraphSpacing: 1.3 },
};

// One look for the background and page across Reader, Zen and Vibe (styles/templates.css). Scenic keeps the illustrated scenes.
export const READER_TEMPLATES = { graphite: 'Graphite', ink: 'Paper and ink', forest: 'Forest', scenic: 'Scenic' };

/** Class names for the reader root; empty for Scenic. An unknown saved value falls back to the default template. */
export const templateClass = (id) => {
  const t = Object.hasOwn(READER_TEMPLATES, id ?? '') ? id : DEFAULT_PREFS.reading.template;
  return t === 'scenic' ? '' : `tpl tpl-${t}`;
};

export const READING_WIDTHS = { narrow: '34rem', comfortable: '42rem', wide: '52rem' };

export function resolveTheme(theme) {
  if (theme === 'system') return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  return theme;
}
