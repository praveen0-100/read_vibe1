// <option>s for a natural-voice picker: the human and featured voices of one language, grouped by accent or engine.
import React from 'react';

export default function VoiceOptions({ voices, lang = 'en' }) {
  const groups = {};
  voices.filter((v) => v.lang === lang && v.featured).forEach((v) => { (groups[v.group] ||= []).push(v); });
  return Object.entries(groups).map(([g, list]) => <optgroup key={g} label={g}>{list.map((v) => <option key={v.id} value={v.id}>{v.name} · {v.gender}</option>)}</optgroup>);
}
