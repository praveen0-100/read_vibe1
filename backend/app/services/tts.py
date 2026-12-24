"""Natural-sounding speech for read-aloud: neural cloud voices with word timings.

Providers (a voice id is `<provider>:<voice>`):
  * edge   — Microsoft neural voices through the `edge-tts` package. No API key. Returns exact word timings.
  * sarvam, gemini, orpheus — the most human voices, used by themselves when their key is set (see human_voices.py).
  * openai — OpenAI speech models (needs READVIBE_OPENAI_API_KEY). Supports narration-style instructions;
             word timings are estimated from character counts.
Synthesised segments are cached on disk, so re-reading a passage costs nothing.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import time

import httpx

from ..config import get_settings
from . import human_voices, languages, speechplan

log = logging.getLogger("readvibe.tts")

try:  # optional dependency: the API still works (with the browser's voices) if it is missing
    import edge_tts
except ImportError:  # pragma: no cover
    edge_tts = None

MAX_CHARS = 1500
DEFAULT_VOICE = "edge:en-US-AvaMultilingualNeural"
NARRATION_STYLE = "Read aloud like a warm, expressive audiobook narrator: natural pacing, gentle emphasis on key ideas, clear diction."

# How a line should *sound*: (rate %, pitch Hz, volume %) relative to the voice's normal delivery. Stage directions such as
# "[in fright]" or "[at the peak of his fury]" are classified into one of these and acted, not read out.
PRESETS: dict[str, tuple[int, int, int]] = {
    "neutral": (0, 0, 0),
    "warm": (-3, 1, 0),
    "excited": (8, 5, 5),
    "serious": (-8, -3, 0),
    "curious": (2, 4, 0),
    "playful": (6, 4, 3),
    "angry": (8, 3, 15),
    "fright": (14, 8, -5),
    "surprise": (4, 7, 5),
    "sad": (-12, -4, -15),
    "whisper": (-10, -2, -35),
    "gentle": (-6, 1, -8),
    "sarcastic": (-4, -5, 0),
    "hesitant": (-8, 0, -5),
    "urgent": (15, 2, 8),
    "solemn": (-14, -3, -3),
}
EMOTIONS = tuple(PRESETS)
_FEELING = {  # for engines that take natural-language direction
    "warm": "warmly", "excited": "with excitement", "serious": "seriously", "curious": "with curiosity", "playful": "playfully",
    "angry": "with sharp, controlled anger", "fright": "in fright, quickly and breathlessly", "surprise": "with astonishment",
    "sad": "sadly, with a heavy voice", "whisper": "in a near whisper", "gentle": "tenderly", "sarcastic": "with dry sarcasm",
    "hesitant": "hesitantly", "urgent": "urgently", "solemn": "solemnly, slowly",
}


def prosody(text: str, emotion: str | None = None, shift: int = 0, delta: tuple[int, int, int] = (0, 0, 0)) -> tuple[str, str, str]:
    """(rate, pitch, volume) strings for edge-tts. Emotion sets the base; the sentence's own punctuation adds the small
    natural lifts a person gives a question or an exclamation; `shift` (Hz) keeps characters apart."""
    rate, pitch, vol = PRESETS.get(emotion or "neutral", PRESETS["neutral"])
    rate, pitch, vol = rate + delta[0], pitch + delta[1], vol + delta[2]  # pace / energy / articulation
    stripped = text.rstrip(" \"”’)")
    if stripped.endswith("?"):
        pitch += 3
    elif stripped.endswith("!"):
        rate += 4
        vol += 8
    if len(text) > 150:
        rate -= 3  # room to breathe on long sentences
    rate = max(-40, min(40, rate))
    pitch = max(-30, min(30, pitch + shift))
    vol = max(-50, min(30, vol))
    return f"{rate:+d}%", f"{pitch:+d}Hz", f"{vol:+d}%"

# English voices (Indian accent first). Indian-language voices come from services/languages.py.
_ENGLISH = [
    ("edge:en-IN-NeerjaNeural", "Neerja", "English · India", "Female", "Natural Indian English"),
    ("edge:en-IN-NeerjaExpressiveNeural", "Neerja Expressive", "English · India", "Female", "Lively Indian English"),
    ("edge:en-IN-PrabhatNeural", "Prabhat", "English · India", "Male", "Natural Indian English"),
    ("edge:en-US-AvaMultilingualNeural", "Ava", "English · United States", "Female", "Warm · expressive"),
    ("edge:en-US-AndrewMultilingualNeural", "Andrew", "English · United States", "Male", "Warm · conversational"),
    ("edge:en-US-EmmaMultilingualNeural", "Emma", "English · United States", "Female", "Bright · friendly"),
    ("edge:en-US-BrianMultilingualNeural", "Brian", "English · United States", "Male", "Calm · clear"),
    ("edge:en-GB-SoniaNeural", "Sonia", "English · United Kingdom", "Female", "Polished"),
    ("edge:en-GB-RyanNeural", "Ryan", "English · United Kingdom", "Male", "Confident"),
    ("edge:en-AU-NatashaNeural", "Natasha", "English · Australia", "Female", "Friendly"),
    ("edge:en-AU-WilliamMultilingualNeural", "William", "English · Australia", "Male", "Relaxed"),
    ("edge:en-CA-ClaraNeural", "Clara", "English · Canada", "Female", "Clear"),
    ("edge:en-IE-EmilyNeural", "Emily", "English · Ireland", "Female", "Soft"),
]


def _featured() -> list[tuple]:
    """(id, name, group, gender, style, lang) — Southern languages first, then the other Indian languages, then English."""
    out = []
    for lang in languages.LANGUAGES:
        if lang.code == "en":
            continue
        for vid, name, gender in lang.voices:
            out.append((vid, name, f"{lang.name} · {lang.native}", gender, f"Natural {lang.name}", lang.code))
    out += [(*v, "en") for v in _ENGLISH]
    return out


FEATURED = _featured()
OPENAI_VOICES = [
    ("openai:coral", "Coral", "OpenAI · multilingual", "Female", "Warm · expressive"),
    ("openai:alloy", "Alloy", "OpenAI", "Neutral", "Balanced"),
    ("openai:sage", "Sage", "OpenAI", "Female", "Calm"),
    ("openai:ash", "Ash", "OpenAI", "Male", "Grounded"),
    ("openai:onyx", "Onyx", "OpenAI", "Male", "Deep"),
]


class TTSError(Exception):
    pass


def providers() -> list[str]:
    out = []
    if edge_tts is not None:
        out.append("edge")
    if get_settings().openai_api_key:
        out.append("openai")
    return out


def available() -> bool:
    return bool(providers())


_live: dict = {"at": 0.0, "voices": []}


def _live_voices() -> list[dict]:
    """Every Microsoft neural voice (cached for a day); empty when offline."""
    if edge_tts is None:
        return []
    if time.time() - _live["at"] < 86400 and _live["voices"]:
        return _live["voices"]
    try:
        raw = asyncio.run(edge_tts.list_voices())
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not list neural voices: %s", exc)
        return _live["voices"]
    _live["voices"] = [
        {"id": f"edge:{v['ShortName']}", "name": v["ShortName"].split("-", 2)[-1].replace("Neural", "").replace("Multilingual", ""),
         "locale": v["Locale"], "gender": v["Gender"], "group": v["Locale"], "lang": v["Locale"][:2]}
        for v in raw if "Neural" in v["ShortName"]
    ]
    _live["at"] = time.time()
    return _live["voices"]


def voices() -> list[dict]:
    featured = {v[0] for v in FEATURED}
    out = [{"id": vid, "name": name, "group": group, "gender": gender, "style": style, "lang": lang, "featured": True}
           for vid, name, group, gender, style, lang in FEATURED if "edge" in providers()]
    if "openai" in providers():
        out += [{"id": vid, "name": name, "group": group, "gender": gender, "style": style, "lang": "multi", "featured": True}
                for vid, name, group, gender, style in OPENAI_VOICES]
    out += [{**v, "featured": True} for v in human_voices.catalogue()]
    out += [{**v, "featured": False} for v in _live_voices() if v["id"] not in featured]
    return out


# ─── Text prep ────────────────────────────────────────────────────────────────
def _clean(text: str) -> str:
    text = speechplan.sanitize(text)
    if not text:
        raise TTSError("Nothing to read")
    if len(text) > MAX_CHARS:
        raise TTSError(f"Text is too long (max {MAX_CHARS} characters per request)")
    return text


def _align(text: str, words: list[tuple[float, float, str]]) -> list[list]:
    """[(start_ms, dur_ms, word)] → [[char_offset, length, start_ms, dur_ms]] positioned in `text`."""
    out, cursor = [], 0
    for start, dur, word in words:
        at = text.find(word, cursor)
        if at < 0:
            continue
        out.append([at, len(word), int(start), int(dur)])
        cursor = at + len(word)
    return out


# ─── Providers ────────────────────────────────────────────────────────────────
async def _edge(text: str, voice: str, delivery: tuple[str, str, str], shown: str | None = None) -> tuple[bytes, list[list], str]:
    audio = bytearray()
    words: list[tuple[float, float, str]] = []
    rate, pitch, volume = delivery
    async for chunk in edge_tts.Communicate(text, voice, rate=rate, volume=volume, pitch=pitch, boundary="WordBoundary").stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
        elif chunk["type"] == "WordBoundary":
            words.append((chunk["offset"] / 10_000, chunk["duration"] / 10_000, chunk["text"]))
    if not audio:
        raise TTSError("The voice service returned no audio")
    return bytes(audio), _align(shown or text, words), "ms"


# Frames of the free voices' MP3 (MPEG-2 Layer III, 24 kHz mono, 48 kbit/s): 144 bytes, 24 ms each
_FRAME_MS = 24.0
_HUSH = bytes.fromhex("fff364c4") + bytes(140)  # one silent frame


def _hush(pair: list[bytes]) -> list[bytes]:
    """The two frames after a cut, played as silence. An MP3 frame may keep up to 255 bytes of its sound in the frames before it, so
    their data stays, and the second one points back at the first (131 bytes) to hand both on to the frame that follows."""
    return [f[:4] + bytes([131 * i]) + bytes(8) + f[13:] for i, f in enumerate(pair)]


def _frames(audio: bytes) -> list[bytes] | None:
    """The clip cut into its frames, or None when it is not in the expected format."""
    if len(audio) < 144 or len(audio) % 144 or any(audio[i] != 0xFF or audio[i + 1] != 0xF3 or audio[i + 2] & 0xFC != 0x64 for i in range(0, len(audio), 144)):
        return None
    return [audio[i:i + 144] for i in range(0, len(audio), 144)]


def _breathe(audio: bytes, words: list[list], text: str, position: str | None) -> tuple[bytes, list[list]]:
    """The engine rests exactly as long after every full stop, which is what gives a machine away. Shorten or lengthen the silence
    after each sentence to the rest a reader would take there (speechplan.breath_ms), and move the word timings with it."""
    frames = _frames(audio)
    spans = speechplan.sentence_spans(text)
    if frames is None or not words or not spans:
        return audio, words
    out: list[bytes] = []
    moved: list[list] = []
    taken = 0  # frames of the original already used
    shift = 0.0  # ms the following words move
    w = 0
    for i, (a, b) in enumerate(spans):
        mine = []
        while w < len(words) and (words[w][0] < b or i == len(spans) - 1):
            mine.append(words[w])
            w += 1
        moved += [[o, n, int(s + shift), d] for o, n, s, d in mine]
        if not mine:
            continue
        silence = mine[-1][2] + mine[-1][3]  # where the last word ends
        if i < len(spans) - 1 and w < len(words):
            gap = words[w][2] - silence
            if gap < 240:  # no real pause here to reshape
                continue
            change = round((speechplan.breath_ms(text[a:b], text[spans[i + 1][0]:spans[i + 1][1]]) - gap) / _FRAME_MS)
            at = int((silence + gap / 2) // _FRAME_MS)  # work in the middle of the silence, away from both words
            cut = min(max(0, -change), int((gap - 200) // _FRAME_MS))
            out += frames[taken:at - cut // 2] + [_HUSH] * max(0, change)
            taken = at - cut // 2 + cut
            if cut or change > 0:
                out += _hush(frames[taken:taken + 2])  # these two looked back across the cut
                taken += 2
            shift += (max(0, change) - cut) * _FRAME_MS
        else:
            end = int((silence + (480 if position == "end" else 260)) // _FRAME_MS) + 1
            out += frames[taken:end]
            taken = len(frames)
    return b"".join(out + frames[taken:]), moved


async def _perform(text: str, voice: str, shown: str, how: dict, again: bool = True) -> tuple[bytes, list[list], str]:
    """One passage in one request (the free service refuses many small ones), then given human pauses."""
    try:
        audio, words, timing = await _edge(text, voice, how, shown)
    except Exception:  # noqa: BLE001 - now and then the service answers with nothing; asking again nearly always works
        if not again:
            raise
        await asyncio.sleep(0.5)
        audio, words, timing = await _edge(text, voice, how, shown)
    return audio, words, timing


def _openai(text: str, voice: str, emotion: str | None = None) -> tuple[bytes, list[list], str]:
    key = get_settings().openai_api_key
    if not key:
        raise TTSError("OpenAI voices need READVIBE_OPENAI_API_KEY")
    r = httpx.post(
        "https://api.openai.com/v1/audio/speech",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": get_settings().openai_tts_model, "voice": voice, "input": text,
              "instructions": NARRATION_STYLE + (f" Deliver this line {_FEELING[emotion]}." if emotion in _FEELING else ""), "response_format": "mp3"},
        timeout=60,
    )
    if r.status_code != 200:
        raise TTSError(f"OpenAI speech request failed ({r.status_code})")
    # no timings from the API: spread time over words by length (the client scales it to the real duration)
    spans = [(m.start(), len(m.group()), len(m.group()) + 2) for m in re.finditer(r"\S+", text)]
    total = sum(w for *_, w in spans) or 1
    acc, words = 0, []
    for at, ln, w in spans:
        words.append([at, ln, acc / total, w / total])
        acc += w
    return r.content, words, "fraction"


# ─── Public API ───────────────────────────────────────────────────────────────
def _gender_of(voice: str) -> str | None:
    if voice.partition(":")[0] in human_voices.LABELS:
        return human_voices.gender_of(voice)
    known = next((v[3] for v in FEATURED if v[0] == voice), None) or next((v["gender"] for v in _live["voices"] if v["id"] == voice), None)
    if known:
        return known
    for lang in languages.LANGUAGES:
        for vid, _name, gender in lang.voices:
            if vid == voice:
                return gender
    return None


def _render(provider: str, name: str, shown: str, emotion: str, shift: int, delta: tuple[int, int, int],
            glossary: dict[str, str] | None, natural: bool = False, position: str | None = None, lang: str = "en", again: bool = True) -> tuple[bytes, list[list], str]:
    """One same-language run → (audio, word timings positioned in `shown`, timing unit). Cached on disk."""
    spoken = speechplan.speakable(speechplan.apply_glossary(shown, glossary))   # respellings and plain pauses reach the engine; the transcript stays as written
    cache_dir = get_settings().storage_dir / "tts"
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{provider}|{name}|{emotion}|{shift}|{delta}|{shown}|{spoken}{f'|v3|{position}' if natural else ''}".encode()).hexdigest()
    audio_path, meta_path = cache_dir / f"{key}.mp3", cache_dir / f"{key}.json"
    if audio_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text("utf-8"))
        return audio_path.read_bytes(), meta["words"], meta["timing"]
    try:
        if provider in human_voices.LABELS:
            audio, words = human_voices.speak(f"{provider}:{name}", spoken, lang, emotion, delta, shown)
            timing = "ms"
        elif provider == "edge":
            audio, words, timing = asyncio.run(_perform(spoken, name, shown, prosody(spoken, emotion, shift, _whole(delta, spoken, natural, position)), again))
            if natural and len(spoken) == len(shown):
                audio, words = _breathe(audio, words, spoken, position)
        else:
            audio, words, timing = _openai(spoken, name, emotion)
    except (TTSError, human_voices.EngineError):
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("TTS failed (%s/%s): %s", provider, name, exc)
        raise TTSError("The voice service is unavailable right now") from exc
    problem = speechplan.check_audio(audio)
    if problem:
        raise TTSError(problem)
    audio_path.write_bytes(audio)
    meta_path.write_text(json.dumps({"words": words, "timing": timing}), "utf-8")
    return audio, words, timing


def synthesize(text: str, voice: str | None = None, emotion: str | None = None, pitch_shift: int = 0, *,
               pace: str | None = None, energy: str | None = None, articulation: str | None = None,
               language: str | None = None, glossary: dict[str, str] | None = None, natural: bool = False,
               position: str | None = None, human: bool = True) -> dict:
    """Voice `text` per the universal multilingual TTS contract.

    The wording is never altered. Language comes from `language` when given, else from the text itself run by run (so
    code-switched text keeps each language's own voice). Anything the engine cannot honour is reported in `notes`."""
    text = _clean(text)
    emotion = speechplan.EMOTION_ALIASES.get((emotion or "").lower(), emotion)
    emotion = emotion if emotion in PRESETS else "neutral"
    pitch_shift = max(-20, min(20, int(pitch_shift or 0)))
    delta = speechplan.style(pace, energy, articulation)
    position = position if position in speechplan.POSITIONS else None
    voice = voice or DEFAULT_VOICE
    provider, _, name = voice.partition(":")
    if not name:
        provider, name = "edge", voice
    if provider in human_voices.LABELS and not human_voices.ready(provider):  # switched off or resting: the native free voice of the same gender
        spoken_lang = human_voices.lang_of(voice) or (language or languages.detect(text)).lower()[:2]
        own = languages.get(spoken_lang).voices or languages.get("en").voices
        provider, _, name = next((v[0] for v in own if v[2] == human_voices.gender_of(voice)), own[0][0]).partition(":")
    if provider not in providers() and provider not in human_voices.LABELS:
        raise TTSError(f"Voice provider “{provider}” isn’t available on this server")
    voice = f"{provider}:{name}"
    notes = speechplan.review_flags(text)

    base = (language or languages.detect(text)).lower()[:2]
    stand_in = human_voices.counterpart(voice, base, _gender_of(voice), default=voice in _HOSTS) if human and provider == "edge" else None
    if stand_in:  # one human voice reads the whole passage, foreign words included
        try:
            shown_voice, prov, nm = stand_in, *stand_in.split(":", 1)
            audio, words, timing = _render(prov, nm, text, emotion, 0, _whole(delta, text, natural, position), glossary, lang=base)
            return _answer(audio, words, timing, shown_voice, base, [(speechplan.Run(text, base), shown_voice)], notes)
        except human_voices.EngineError as exc:
            log.info("Human voice %s is resting: %s", stand_in, exc)
            notes.append(f"{human_voices.LABELS[prov]} is not available right now ({exc}), so the free native voice read this.")

    if speechplan.voice_lang(voice) is None and not (provider == "edge" and base in languages.BY_CODE and base != "en"):  # multilingual voice: one pass, the engine handles the languages itself
        lang = (language or languages.detect(text)).lower()[:2]
        plan = [(speechplan.Run(text, lang), voice)]
    else:
        lang = (language or "").lower()[:2] or None
        pieces = [speechplan.Run(text, lang)] if lang else speechplan.runs(text)
        plan = []
        for run in pieces:
            use, note = speechplan.resolve_voice(voice, run.lang, _gender_of(voice))
            if note and note not in notes:
                notes.append(note)
            plan.append((run, use))
        lang = lang or pieces[0].lang

    audio, words, timing, cursor, offset_ms = b"", [], "ms", 0, 0.0
    for run, use in plan:
        prov, _, nm = use.partition(":")
        try:
            if prov == "edge":
                a, w, t, who = _render_edge(nm, run.text, emotion, pitch_shift, delta, glossary, natural, position, run.lang)
                if who != nm:
                    plan = [(r, f"edge:{who}" if r is run else v) for r, v in plan]
                    notes.append("The chosen voice is not answering right now, so a similar one read this.")
            else:
                a, w, t = _render(prov, nm, run.text, emotion, pitch_shift, _whole(delta, run.text, natural, position), glossary, False, position, run.lang)
        except human_voices.EngineError:  # a human voice the reader chose by name
            own = languages.get(run.lang).voices or languages.get("en").voices
            use = next((v[0] for v in own if v[2] == human_voices.gender_of(use)), own[0][0])
            a, w, t, who = _render_edge(use.partition(":")[2], run.text, emotion, pitch_shift, delta, glossary, natural, position, run.lang)
            use = f"edge:{who}"
            plan = [(r, use if r is run else v) for r, v in plan]
            notes.append("The voice you chose is not available right now, so the free native voice read this.")
        at = text.find(run.text, cursor)
        at = cursor if at < 0 else at
        if len(plan) == 1:
            audio, words, timing = a, w, t
        else:  # join runs: shift this run's char offsets and (millisecond) times past the previous ones
            audio += a
            words += [[c + at, ln, s + offset_ms, d] for c, ln, s, d in w]
            if w:
                offset_ms = w[-1][2] + offset_ms + w[-1][3] + 120
        cursor = at + len(run.text)
    if len(plan) > 1:
        notes.append("Language changes inside this text were voiced by separate language voices; word timings across the joins are approximate.")
    return _answer(audio, words, timing, plan[0][1], lang, plan, notes)


# the first voices of each language are the hosts of the audio overview; they get the narrators of the human engines
_HOSTS = {v[0] for lang in languages.LANGUAGES for v in lang.voices} | {DEFAULT_VOICE, "edge:en-US-AndrewMultilingualNeural"}


def _whole(delta: tuple[int, int, int], text: str, natural: bool, position: str | None) -> tuple[int, int, int]:
    """The delivery for engines that read a passage in one go and vary the sentences themselves."""
    h = speechplan.human_delta(text, position) if natural else (0, 0, 0)
    return delta[0] + h[0], delta[1] + h[1], delta[2] + h[2]


_down: dict[str, float] = {}  # free voice → do not try it before this time (single voices go missing for minutes to hours)
_DOWN_FOR = 600  # seconds


def _siblings(name: str) -> list[str]:
    """The voices that can take over from `name`: the same language and gender (a Tamil voice from Sri Lanka or Singapore, an English
    one with another accent), then the language's other native voice."""
    lang, gender = name[:2], _gender_of(f"edge:{name}")
    known = {v[0]: v for v in FEATURED if v[5] == lang}
    pool = [(vid, v[3]) for vid, v in known.items()] + [(v["id"], v["gender"]) for v in _live_voices() if v["lang"] == lang and v["id"] not in known]
    ids = [vid.partition(":")[2] for want in (True, False) for vid, g in pool if (g == gender) is want]
    return [i for i in dict.fromkeys(ids) if i != name and _down.get(i, 0) < time.time()][:2]


def _render_edge(name: str, text: str, *args, **kwargs) -> tuple[bytes, list[list], str, str]:
    """`_render` for a free voice, handing over to a sibling when that one voice is not answering. Also returns who read it."""
    if _down.get(name, 0) < time.time():
        try:
            return (*_render("edge", name, text, *args, **kwargs), name)
        except TTSError as exc:
            failure = exc
            _down[name] = time.time() + _DOWN_FOR
    else:
        failure = None
    for who in _siblings(name):
        try:
            return (*_render("edge", who, text, *args, again=False, **kwargs), who)
        except TTSError as exc:
            failure = exc
            _down[who] = time.time() + _DOWN_FOR
    _down.clear()  # none of them answered: the service itself is away, so no voice is to blame
    raise failure or TTSError("The voice service is unavailable right now")


def _answer(audio: bytes, words: list, timing: str, voice: str, lang: str | None, plan: list, notes: list[str]) -> dict:
    return {"audio": base64.b64encode(audio).decode(), "mime": "audio/mpeg", "voice": voice, "words": words, "timing": timing,
            "language": lang, "segments": [{"text": r.text, "language": r.lang, "voice": v} for r, v in plan], "notes": notes}
