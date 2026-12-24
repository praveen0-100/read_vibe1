// First-use guidance: a welcome tour for a fresh account and a short guide the first time each feature is opened.
// "Seen" state is kept per account on this device, so a returning user is only shown what they have not met yet.
export const TOUR = [
  { scene: 'upload', title: 'Welcome to ReadVibe', text: 'Your library, reader, audiobooks, slides and study tools in one place. Here is a 30-second look at how it fits together.', bullets: ['Press / to search anything', 'Press u to add a document', 'Press g then a letter to jump between sections'] },
  { scene: 'reading', title: 'Add a document and read it', text: 'Upload a PDF, EPUB, DOCX or text file, or pick a free book in Discover. It opens as a book with chapters.', bullets: ['Reader, Zen and Vibe change the look and mood', 'Select any text to ask the AI companion or save a note', 'The headphone button reads it aloud in any language'] },
  { scene: 'audio', title: 'Listen anywhere', text: 'Turn any book into an audiobook, or stream free audiobooks and podcasts from Discover.', bullets: ['The mini player follows you across the app', 'Set speed and a sleep timer', 'Scroll or swipe up in the player for the Up next queue'] },
  { scene: 'empty', title: 'Create and study', text: 'Make slide decks and cited research from your sources, then remember it with spaced-repetition cards and quizzes.', bullets: ['Presentations: file to slides, present, export .pptx', 'Research: a question to a cited draft', 'Study: flashcards and AI or hand-made quizzes'] },
];

export const GUIDES = {
  '/discover': { key: 'discover', scene: 'reading', title: 'Discover free reading and listening', bullets: ['Switch between E-books, Audiobooks, Podcasts and Courses', 'On Audiobooks and Podcasts, pick an audio language and translate titles into yours', 'Tap Listen to play; scroll up in the player for the queue', 'Add any book to your library to read it with the AI companion'] },
  '/library': { key: 'library', scene: 'upload', title: 'Your library', bullets: ['Upload up to 5 GB: PDF, EPUB, DOCX, TXT and more', 'Use collections, search and sorting to organise', 'Switch between the grid and the list', 'Open a book to start reading where you left off'] },
  '/read': { key: 'read', scene: 'reading', title: 'Reading modes and the AI companion', bullets: ['Reader, Zen and Vibe change the page and mood; tap the centre of the page on a phone to show the bars', 'Select text to ask a question, define a word or save a note', 'The AI panel can summarise, build a mind map and explain concepts with MCQs', 'The headphone button reads aloud with voices, languages and sounds'] },
  '/audio': { key: 'audio', scene: 'audio', title: 'Audio Studio', bullets: ['Generate an audiobook from any document', 'Build a queue, albums and playlists', 'Control speed and a sleep timer from the player', 'Collab studio lets you voice a script with several speakers'] },
  '/decks': { key: 'decks', scene: 'upload', title: 'Presentations', bullets: ['Drop a file or paste a topic and it becomes slides', 'Pick a theme and edit any slide', 'Present with the presenter view and notes', 'Export to .pptx to open in PowerPoint'] },
  '/research': { key: 'research', scene: 'empty', title: 'Research Studio', bullets: ['Start with a question or add your own sources', 'ReadVibe searches papers and keeps citations', 'Draft sections and check every claim against its source'] },
  '/study': { key: 'study', scene: 'reading', title: 'Study: coach, cards and quizzes', bullets: ['The coach finds your weak topics and plans each day up to an exam', 'Flashcards use spaced repetition, so you review what you are about to forget', 'Quizzes: let the AI write one, then change it with a prompt or by hand', 'Create a quiz from any lesson in the reader'] },
  '/notes': { key: 'notes', scene: 'empty', title: 'Notebook', bullets: ['Highlights and notes from every book gather here', 'Search and filter by book', 'Click a note to jump back to the passage'] },
};

export function guideFor(pathname) {
  const base = `/${(pathname || '/').split('/')[1] || ''}`;
  return GUIDES[base] || null;
}

const keyOf = (uid) => `rv.tips.${uid || 'anon'}`;
export function loadSeen(uid) { try { return JSON.parse(localStorage.getItem(keyOf(uid)) || '{}') || {}; } catch { return {}; } }
export function saveSeen(uid, seen) { try { localStorage.setItem(keyOf(uid), JSON.stringify(seen)); } catch { /* storage unavailable */ } }
export function resetTips(uid) { try { localStorage.removeItem(keyOf(uid)); } catch { /* storage unavailable */ } window.dispatchEvent(new Event('rv:tips-reset')); }
