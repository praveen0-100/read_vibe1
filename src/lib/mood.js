// Moods re-colour the whole app (surfaces, glow, accent) from two hues, so the interface can match how the reader feels.
// `h` is the hue of the surfaces, `a` the hue of the accent; the stylesheet (styles/studio.css) turns them into the palette.
// "auto" follows the time of day: gentle in the morning, sharp through the working day, warm in the evening, dim at night.
import { Cherry, Coffee, Droplets, Flame, Flower2, Gem, Leaf, Moon, Mountain, Palette, Snowflake, Sprout, Sun, Sunrise, Sunset, Target, TreePine, Waves, Zap } from 'lucide-react';

export const MOODS = [
  { id: 'auto', label: 'Auto', blurb: 'Follows the time of day', icon: Sunrise },
  { id: 'classic', label: 'Classic', blurb: 'The original ReadVibe look', icon: Palette, h: 24, a: 17 },
  { id: 'calm', label: 'Calm', blurb: 'Soft sage and mist for easy reading', icon: Leaf, h: 165, a: 162 },
  { id: 'focus', label: 'Focus', blurb: 'Cool indigo that keeps you on the page', icon: Target, h: 228, a: 232 },
  { id: 'cozy', label: 'Cozy', blurb: 'Warm amber, like a lamp and a blanket', icon: Coffee, h: 30, a: 34 },
  { id: 'energize', label: 'Energise', blurb: 'Bright coral-pink for a lively session', icon: Zap, h: 348, a: 352 },
  { id: 'ocean', label: 'Ocean', blurb: 'Clear blue, unhurried and open', icon: Waves, h: 199, a: 196 },
  { id: 'bloom', label: 'Bloom', blurb: 'Orchid and rose for creative work', icon: Flower2, h: 318, a: 322 },
  { id: 'forest', label: 'Forest', blurb: 'Deep pine green, quiet and grounded', icon: TreePine, h: 140, a: 142 },
  { id: 'mint', label: 'Mint', blurb: 'Fresh and light, like a morning walk', icon: Sprout, h: 152, a: 150 },
  { id: 'lime', label: 'Lime', blurb: 'Sharp citrus green that wakes you up', icon: Droplets, h: 86, a: 84 },
  { id: 'sunrise', label: 'Sunrise', blurb: 'Golden light for early starts', icon: Sun, h: 42, a: 40 },
  { id: 'sunset', label: 'Sunset', blurb: 'Burnt orange fading into dusk', icon: Sunset, h: 14, a: 12 },
  { id: 'ember', label: 'Ember', blurb: 'Glowing red-orange, intense and warm', icon: Flame, h: 6, a: 8 },
  { id: 'berry', label: 'Berry', blurb: 'Rich wine and raspberry', icon: Cherry, h: 338, a: 342 },
  { id: 'lavender', label: 'Lavender', blurb: 'Soft violet for slow evenings', icon: Gem, h: 280, a: 284 },
  { id: 'teal', label: 'Teal', blurb: 'Lagoon green-blue, clear and calm', icon: Droplets, h: 182, a: 178 },
  { id: 'frost', label: 'Frost', blurb: 'Icy blue-grey, crisp and clean', icon: Snowflake, h: 208, a: 204 },
  { id: 'slate', label: 'Slate', blurb: 'Neutral stone grey, nothing distracting', icon: Mountain, h: 220, a: 214 },
  { id: 'mocha', label: 'Mocha', blurb: 'Coffee brown, cosy and low-key', icon: Coffee, h: 20, a: 26 },
  { id: 'night', label: 'Night', blurb: 'Deep violet for late hours', icon: Moon, h: 262, a: 266 },
];

export const MOOD_IDS = new Set(MOODS.map((m) => m.id));

/** Which mood "auto" means at a given moment. */
export function autoMood(date = new Date()) {
  const hour = date.getHours();
  if (hour >= 5 && hour < 10) return 'calm';
  if (hour >= 10 && hour < 17) return 'focus';
  if (hour >= 17 && hour < 21) return 'cozy';
  return 'night';
}

/** The concrete mood id to paint with (never "auto"). */
export function resolveMood(mood, date = new Date()) {
  if (mood === 'auto') return autoMood(date);
  return MOOD_IDS.has(mood) ? mood : 'classic';
}

export const moodById = (id) => MOODS.find((m) => m.id === id) || MOODS[1];

/** Two CSS colours that sum a mood up, for swatches. */
export function moodSwatch(id, light = false) {
  const m = moodById(id === 'auto' ? autoMood() : id);
  const h = m.h ?? 24;
  const a = m.a ?? 17;
  return light
    ? [`hsl(${h} 38% 94%)`, `hsl(${a} 62% 48%)`]
    : [`hsl(${h} 20% 9%)`, `hsl(${a} 72% 64%)`];
}
