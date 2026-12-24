// What the Textbook reading style shows beside the text. Everything is taken from the section itself: a figure it states and the
// words it uses most. Nothing is generated or rated, so a panel can never claim something the book does not say.

/** The four chapter inks; sections take them in turn (matching CSS: .tb-ink-0 … .tb-ink-3). */
export const inkOf = (chapterIndex) => (((chapterIndex || 0) % 4) + 4) % 4;

const STOP = new Set(`about above across after again against almost along already also although always among another anything around away
back became because been before began behind being below between both came cannot come could does doing done down during each either else
even ever every everything face fact find first five four from gave give goes going gone good great hand hands have having head hear heard
here herself himself however indeed into itself just keep kept knew know known last least left less like little long look looked looking
made make many matter mean might more most much must myself near never next nothing once only onto other others ought over perhaps place
quite rather really right round said same seem seemed seems seen shall should side since some something soon still stood such sure take
taken tell than that their them themselves then there therefore these they thing things think this those though thought three through
thus time told took toward towards turned under until upon used very want wanted well went were what when where whether which while whole
whom whose will with within without would year years your yours yourself asked came chapter section page called says like does back`.split(/\s+/));

/** Uploads often lose their heading marks: a short line with no closing punctuation, followed by a real paragraph, was a heading. */
export const looksLikeHeading = (text, next) => text.length <= 60 && /^[\p{Lu}\d]/u.test(text) && /\p{L}{2}/u.test(text) && !/[.!?,;:…—–"”’)-]$/.test(text)
  && !!next && next.length >= 60 && /[.!?…]["”’)]*$/.test(next);

/** The section's most used content words, with honest counts. English only: other languages would need their own stop list. */
export function keyTerms(text, lang = 'en', limit = 3) {
  if (!/^en/i.test(lang || '')) return [];
  const seen = new Map();
  for (const raw of (text || '').match(/\p{L}[\p{L}'’-]*\p{L}/gu) || []) {
    const word = raw.replace(/['’]s$/i, '');
    const key = word.toLowerCase();
    if (key.length < 4 || /['’]/.test(key) || STOP.has(key)) continue;
    const t = seen.get(key) || { count: 0, lower: 0, form: word };
    t.count += 1;
    if (word === key) t.lower += 1;
    else if (word !== word.toUpperCase()) t.form = word;
    seen.set(key, t);
  }
  return [...seen.entries()]
    .filter(([, t]) => t.count >= 3)
    .map(([key, t]) => ({ term: t.lower ? key[0].toUpperCase() + key.slice(1) : t.form, count: t.count, weight: t.count * (t.lower ? 1 : 1.5) }))
    .sort((a, b) => b.weight - a.weight || a.term.localeCompare(b.term))
    .slice(0, limit)
    .map(({ term, count }) => ({ term, count }));
}

const ABBREV = /\b(Mr|Mrs|Ms|Dr|St|No|Prof|Vol|vs)\./g;
const DOT = '\u2024'; // stands in for an abbreviation's full stop while sentences are split
const sentencesOf = (p) => (p.replace(ABBREV, `$1${DOT}`).match(/(?:[^.!?]|[.!?](?!["”’)]?(?:\s|$)))+(?:[.!?]+["”’)]*|$)/g) || [])
  .map((s) => s.replaceAll(DOT, '.').trim());
const NUMBER = /(^|[^\p{L}\d.,/[-])([$£€₹]?\d[\d,]*(?:\.\d+)?(?:\s?%|s\b)?)(?![\p{L}\d/\]-]|[.,]\d)/gu;
const FRONT_MATTER = /copyright|isbn|©|all rights reserved|\bfig(ure)?\b|\bchapter\b|\bpages?\b|\bpp?\./i;

const scoreOf = (n) => {
  const value = parseFloat(n.replace(/[^\d.]/g, ''));
  if (/[$£€₹%]|\d\.\d/.test(n)) return 4;
  if (/^[12]\d{3}s?$/.test(n)) return 3;
  return value >= 10 ? 2 : 0;
};

/** A long sentence is cut at word boundaries around the number, with ellipses where something was left out. */
function excerpt(sentence, at, max = 150) {
  if (sentence.length <= max) return sentence;
  let start = Math.max(0, Math.min(at - max / 2, sentence.length - max));
  if (start) start = sentence.indexOf(' ', start) + 1;
  let end = Math.min(sentence.length, start + max);
  if (end < sentence.length) end = Math.max(sentence.lastIndexOf(' ', end), at + 1);
  return `${start ? '…' : ''}${sentence.slice(start, end).trim()}${end < sentence.length ? '…' : ''}`;
}

/** The most telling figure the section states, with the sentence it comes from; null when it states none. */
export function keyNumber(paragraphs) {
  let best = null;
  for (const p of paragraphs || []) {
    if (!/\d/.test(p)) continue;
    for (const s of sentencesOf(p)) {
      if (FRONT_MATTER.test(s)) continue;
      for (const m of s.matchAll(NUMBER)) {
        const value = m[2].replace(/,$/, '').replace(/\s/g, '');
        const score = scoreOf(value);
        if (score && value.length <= 9 && (!best || score > best.score)) best = { value, score, text: excerpt(s, m.index + m[1].length) };
      }
    }
  }
  return best && { value: best.value, text: best.text };
}

/** Progress as five dots, the way the reference book shows its ratings. Any progress at all fills the first one. */
export const progressDots = (percent) => (percent > 0 ? Math.min(5, Math.max(1, Math.round(percent / 20))) : 0);
