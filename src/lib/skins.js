// Design styles: whole-interface looks taken from the reference UI kits in src/images/references.
// A style re-colours and re-shapes the app (surfaces, accent, radius, type, buttons, navigation); it works in both light and
// dark mode. The id "default" is the original mood-based ReadVibe look, not the opening style (that is DEFAULT_SKIN). The CSS lives in styles/skins.css, keyed on html[data-skin].
// `light` / `dark` are [background, surface, accent] swatches for the picker.

export const SKIN_GROUPS = [
  { id: 'light', label: 'Light styles' },
  { id: 'both', label: 'Light and dark' },
  { id: 'desk', label: 'Dashboard and audio' },
  { id: 'calm', label: 'Zen and Vibe' },
  { id: 'mobile', label: 'Phone styles' },
  { id: 'dark', label: 'Premium dark' },
  { id: 'easy', label: 'Easy mode' },
];

export const SKINS = [
  { id: 'default', group: 'both', label: 'ReadVibe', blurb: 'The original look, tinted by your mood', light: ['#f6f4f0', '#ffffff', '#c8653c'], dark: ['#100f0d', '#181614', '#e8895f'] },

  { id: 'lavender', group: 'light', label: 'Lavender Kit', blurb: 'Soft lilac, indigo buttons, roomy white cards', ref: 'UI', light: ['#f1eeff', '#ffffff', '#5b3de4'], dark: ['#14112b', '#1d1940', '#8a73ff'] },
  { id: 'frost', group: 'light', label: 'Frost', blurb: 'Icy blue-white, red highlights, black action button', ref: 'Theme style 1', light: ['#eef2fd', '#ffffff', '#ff4343'], dark: ['#0f1320', '#181d30', '#ff5a5a'] },
  { id: 'sunny', group: 'light', label: 'Sunny Cream', blurb: 'Warm cream, butter yellow, espresso cards', ref: 'Theme 3', light: ['#f7f6f2', '#ffffff', '#f2b93b'], dark: ['#17120c', '#231c13', '#f5c860'] },

  { id: 'dashboard', group: 'desk', label: 'Dashboard Lime', blurb: 'Floating rail, black pills, lime highlights, capsule charts', ref: 'Dashboard', light: ['#e8ebf2', '#ffffff', '#d4f53c'], dark: ['#0b0e14', '#151a23', '#d4f53c'] },
  { id: 'podcast', group: 'desk', label: 'Podcast Dark', blurb: 'Library rows, amber chips and a big square player', ref: 'Audio library', light: ['#fdf8f3', '#ffffff', '#c77d00'], dark: ['#121212', '#1e1d20', '#f2b43c'] },

  { id: 'studio', group: 'both', label: 'Studio Blue', blurb: 'Neutral greys with a clean blue; one design, light and dark', ref: 'Theme 2', light: ['#f3f3f4', '#ffffff', '#1f84ff'], dark: ['#121315', '#1c1e21', '#4c9dff'] },

  { id: 'moon', group: 'calm', label: 'Silent Moon', blurb: 'Midnight navy and periwinkle for Zen and Vibe', ref: 'Zen mode', light: ['#eef0ff', '#ffffff', '#6c74e8'], dark: ['#0f1235', '#1b1f55', '#8e97fd'] },

  { id: 'android', group: 'mobile', label: 'Stock Android', blurb: 'Material surfaces, orange tonal accent, round FAB', ref: 'Stock Android', light: ['#fff7f1', '#ffffff', '#ff6f0f'], dark: ['#17110d', '#241a14', '#ff9147'] },
  { id: 'wallet', group: 'mobile', label: 'Screen UI', blurb: 'Clean white screens, one confident blue, floating tab bar', ref: 'Screen UI, Mobile screen', light: ['#f5f7fd', '#ffffff', '#2b5cf0'], dark: ['#0b1020', '#141b33', '#5b86ff'] },
  { id: 'magazine', group: 'light', label: 'Magazine', blurb: 'Editorial serif headings, yellow, pink and cyan accents', ref: 'Magazine style', light: ['#ffffff', '#f7f3ff', '#6a1fd0'], dark: ['#110c1c', '#1b1430', '#c28bff'] },

  { id: 'premium', group: 'dark', label: 'Premium Dark', blurb: 'True black, gradient playlists, glowing player', ref: 'Mobile premium dark', light: ['#f4f4f6', '#ffffff', '#ff4a3d'], dark: ['#000000', '#121212', '#ff4a3d'] },

  { id: 'kit', group: 'light', label: 'Component Kit', blurb: 'Indigo, yellow and pill-shaped components', ref: 'Icons, buttons and cards', light: ['#f4f4f8', '#ffffff', '#6c6be8'], dark: ['#10102a', '#1a1a3f', '#8c8bff'] },

  { id: 'easy', group: 'easy', label: 'Easy Mode', blurb: 'Big type, black and white, one orange action', ref: 'Easy mode', light: ['#f2f2f2', '#ffffff', '#ff3b0a'], dark: ['#050505', '#131313', '#ff4a1c'] },
];

/** The style a new reader opens with. index.html repeats it so the first paint already has it (checked by skins.test.js). */
export const DEFAULT_SKIN = 'premium';

export const SKIN_IDS = new Set(SKINS.map((s) => s.id));
export const resolveSkin = (id) => (SKIN_IDS.has(id) ? id : DEFAULT_SKIN);
export const skinById = (id) => SKINS.find((s) => s.id === resolveSkin(id)) || SKINS[0];
