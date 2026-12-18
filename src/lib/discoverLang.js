// Languages for Discover audiobooks and podcasts: filter by the language the audio is in, and translate titles into yours.
// `archive` is how LibriVox / Internet Archive name the language; `store` is the Apple Podcasts storefront that carries most shows in it.
export const DISCOVER_LANGS = [
  { code: 'ta', label: 'Tamil', native: 'தமிழ்', archive: 'Tamil', store: 'IN' },
  { code: 'te', label: 'Telugu', native: 'తెలుగు', archive: 'Telugu', store: 'IN' },
  { code: 'ml', label: 'Malayalam', native: 'മലയാളം', archive: 'Malayalam', store: 'IN' },
  { code: 'kn', label: 'Kannada', native: 'ಕನ್ನಡ', archive: 'Kannada', store: 'IN' },
  { code: 'hi', label: 'Hindi', native: 'हिन्दी', archive: 'Hindi', store: 'IN' },
  { code: 'mr', label: 'Marathi', native: 'मराठी', archive: 'Marathi', store: 'IN' },
  { code: 'bn', label: 'Bengali', native: 'বাংলা', archive: 'Bengali', store: 'IN' },
  { code: 'gu', label: 'Gujarati', native: 'ગુજરાતી', archive: 'Gujarati', store: 'IN' },
  { code: 'pa', label: 'Punjabi', native: 'ਪੰਜਾਬੀ', archive: 'Punjabi', store: 'IN' },
  { code: 'ur', label: 'Urdu', native: 'اردو', archive: 'Urdu', store: 'IN' },
  { code: 'en', label: 'English', native: 'English', archive: 'English', store: 'US' },
  { code: 'es', label: 'Spanish', native: 'Español', archive: 'Spanish', store: 'ES' },
  { code: 'fr', label: 'French', native: 'Français', archive: 'French', store: 'FR' },
  { code: 'de', label: 'German', native: 'Deutsch', archive: 'German', store: 'DE' },
  { code: 'ar', label: 'Arabic', native: 'العربية', archive: 'Arabic', store: 'SA' },
  { code: 'ja', label: 'Japanese', native: '日本語', archive: 'Japanese', store: 'JP' },
  { code: 'zh', label: 'Chinese', native: '中文', archive: 'Chinese', store: 'CN' },
];
export const langOf = (code) => DISCOVER_LANGS.find((l) => l.code === code) || null;

const KEY = 'rv.discover.langs';
export const loadLangs = () => { try { return { audio: 'all', translate: 'off', ...JSON.parse(localStorage.getItem(KEY) || '{}') }; } catch { return { audio: 'all', translate: 'off' }; } };
export const saveLangs = (v) => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* storage unavailable */ } };
