"""AI voices that sound like native speakers in a studio, used in place of the free ones whenever a key for them is present.

Engines, best first for each language:
  * sarvam  — Bulbul: narrators made for Tamil, Telugu, Kannada, Malayalam and the other Indian languages (READVIBE_SARVAM_API_KEY)
  * gemini  — Gemini speech, expressive in every language ReadVibe reads except Urdu; has a free tier (READVIBE_GEMINI_API_KEY)
  * orpheus — Orpheus on Groq, American English (READVIBE_GROQ_API_KEY, after accepting the model's terms in the Groq console)

`counterpart()` maps a free voice to the human one of the same language, accent and gender, so readers keep their choice of voice.
An engine that fails or runs out of quota rests for a while and says why; `tts.py` then uses the free native voice, never silence.
"""
from __future__ import annotations

import base64
import hashlib
import io
import re
import time
import wave
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np

from ..config import get_settings

try:
    import lameenc
except ImportError:  # pragma: no cover - the engines need it to return MP3
    lameenc = None

RATE = 24000  # Hz, mono: the same as the free voices, so clips can be joined
TIMEOUT = 14  # seconds

# language → gender → speakers; the first is the default host, the others keep the characters of a story apart
_SARVAM = {
    "ta": {"Female": ["meenakshi_ta_narration", "nila_ta_customer"], "Male": ["vijay_ta_narration", "gokul_ta_narration", "senthil_ta_documentary"]},
    "te": {"Female": ["kavitha_te_narration", "lavanya_te_narration", "mounika_te_narration"], "Male": ["raviteja_te_narration", "tarun_te_narration", "venkat_te_narration"]},
    "ml": {"Female": ["anagha_ml_companion", "nimisha_ml_companion"], "Male": ["midhun_ml_companion", "sreejith_ml_customer"]},
    "kn": {"Female": ["suchitra_kn_narration", "chaitra_kn_narration"], "Male": ["prajwal_kn_narration", "chetan_kn_conversation"]},
    "hi": {"Female": ["shilpa_hi_narration", "roopa_hi_narration", "tanya_hi_narration"], "Male": ["ratan_hi_documentary", "mahesh_hi_documentary"]},
    "mr": {"Female": ["mrunal_mr_narration", "neha_mr_narration"], "Male": ["soham_mr_narration", "mukul_mr_stories"]},
    "bn": {"Female": ["roopa_bn_conversational"], "Male": ["arnab_bn_conversation"]},
    "gu": {"Female": ["pooja_gu_conversational"], "Male": ["bhavik_gu_conversation"]},
    "pa": {"Male": ["anand_pa_conversation"]},
    "or": {"Female": ["barsha_or_stories"], "Male": ["debasish_or_narration"]},
    "en": {"Female": ["ishita_en_stories", "aditi_en_stories"], "Male": ["shubh_en_audiobook", "sarang_en_narration"]},
}
_GEMINI = {"Female": ["Sulafat", "Achernar", "Aoede", "Leda", "Kore"], "Male": ["Algieba", "Achird", "Iapetus", "Umbriel", "Charon"]}
_GEMINI_LANGS = ("ta", "te", "ml", "kn", "hi", "mr", "bn", "gu", "pa", "or", "en")
_ORPHEUS = {"Female": ["hannah", "autumn", "diana"], "Male": ["daniel", "troy", "austin"]}

_ACCENT = {"en-IN": "a natural Indian English accent", "en-GB": "a natural British accent", "en-AU": "a natural Australian accent",
           "en-CA": "a natural Canadian accent", "en-IE": "a natural Irish accent", "en-US": "a natural American accent"}
_FEEL = {  # emotion → what a director would say, and Orpheus' one-word direction
    "warm": ("warmly", "warm"), "excited": ("with real excitement", "excited"), "serious": ("seriously", "serious"), "curious": ("with curiosity", "curious"),
    "playful": ("playfully, half smiling", "playful"), "angry": ("with sharp, controlled anger", "angry"), "fright": ("in fright, breathless", "scared"),
    "surprise": ("with astonishment", "surprised"), "sad": ("sadly, with a heavy voice", "sad"), "whisper": ("in a near whisper", "whisper"),
    "gentle": ("tenderly", "gentle"), "sarcastic": ("with dry sarcasm", "sarcastic"), "hesitant": ("hesitantly", "hesitant"),
    "urgent": ("urgently", "urgent"), "solemn": ("solemnly and slowly", "solemn"),
}

LABELS = {"sarvam": "Sarvam Bulbul", "gemini": "Gemini", "orpheus": "Orpheus"}
_spoken: set[str] = set()  # engines that have read something since the server started
_rest: dict[str, tuple[float, str]] = {}  # engine → (resting until, why)


class EngineError(Exception):
    def __init__(self, message: str, rest: float):
        super().__init__(message)
        self.rest = rest


def _key(engine: str) -> str | None:
    s = get_settings()
    return {"sarvam": s.sarvam_api_key, "gemini": s.gemini_api_key, "orpheus": s.groq_api_key}[engine]


def ready(engine: str) -> bool:
    return bool(lameenc and get_settings().human_voices and _key(engine)) and time.time() >= _rest.get(engine, (0, ""))[0]


def status() -> list[dict]:
    """What Settings shows: which engines are on, and why one is not."""
    langs = {"sarvam": list(_SARVAM), "gemini": list(_GEMINI_LANGS), "orpheus": ["en"]}
    out = []
    for engine, label in LABELS.items():
        until, why = _rest.get(engine, (0, ""))
        resting = time.time() < until
        state = "off" if not (_key(engine) and get_settings().human_voices) else "resting" if resting else "on" if engine in _spoken else "untried"
        out.append({"id": engine, "name": label, "state": state, "reason": why if resting else "", "languages": langs[engine]})
    return out


# ─── Which voice ──────────────────────────────────────────────────────────────
def _engines(lang: str, locale: str) -> list[str]:
    if lang == "en" and locale != "en-IN":
        order = ["gemini", "orpheus"] if locale in ("en-US", "") else ["gemini"]
    else:
        order = ["sarvam", "gemini"]
    return [e for e in order if ready(e) and (e != "sarvam" or lang in _SARVAM) and (e != "gemini" or lang in _GEMINI_LANGS)]


def _pool(engine: str, lang: str) -> dict[str, list[str]]:
    return _SARVAM.get(lang, {}) if engine == "sarvam" else _GEMINI if engine == "gemini" else _ORPHEUS


def counterpart(voice: str, lang: str, gender: str | None, *, default: bool = True) -> str | None:
    """The human voice that stands in for a free one, or None. `default` voices get the narrator; any other voice gets a steady pick of
    its own, so two characters do not end up sharing one."""
    locale = voice.partition(":")[2][:5] if lang == "en" else ""
    for engine in _engines(lang, locale):
        pool = _pool(engine, lang).get(gender or "Female")
        if not pool:
            continue
        pick = pool[0] if default else pool[int(hashlib.sha1(voice.encode()).hexdigest(), 16) % len(pool)]
        return f"{engine}:{pick}" + (f"@{locale}" if engine == "gemini" and locale else "")
    return None


def catalogue(lang: str | None = None) -> list[dict]:
    """Every human voice that can be chosen right now."""
    out = []
    for engine in LABELS:
        if not ready(engine):
            continue
        for code in ([lang] if lang else _SARVAM):
            if (engine == "gemini" and code not in _GEMINI_LANGS) or (engine == "orpheus" and code != "en"):
                continue
            for gender, names in _pool(engine, code).items():
                out += [{"id": f"{engine}:{n}" + (f"@{code}" if engine == "gemini" else ""), "name": n.split("_")[0].capitalize(), "gender": gender,
                         "lang": code, "group": LABELS[engine], "style": "Human · native narrator" if engine == "sarvam" else "Human · expressive", "human": True} for n in names]
    return out


def gender_of(voice: str) -> str | None:
    engine, _, name = voice.partition(":")
    name = name.partition("@")[0]
    pools = _SARVAM.values() if engine == "sarvam" else [_GEMINI if engine == "gemini" else _ORPHEUS]
    return next((g for p in pools for g, names in p.items() if name in names), None)


def lang_of(voice: str) -> str | None:
    """The one language a voice speaks, or None when it speaks them all."""
    engine, _, name = voice.partition(":")
    if engine == "orpheus":
        return "en"
    return next((code for code, p in _SARVAM.items() if any(name in names for names in p.values())), None) if engine == "sarvam" else None


# ─── Speaking ─────────────────────────────────────────────────────────────────
def _fail(engine: str, res: httpx.Response) -> EngineError:
    try:
        err = res.json().get("error") or {}
    except ValueError:
        err = {}
    text = str(err.get("message") if isinstance(err, dict) else err).lower()
    if "terms" in text:
        return EngineError("Accept this voice's terms in the Groq console to switch it on", 600)
    if res.status_code in (401, 403):
        return EngineError("The key was not accepted", 1800)
    if res.status_code == 402:
        return EngineError("The credits are used up", 6 * 3600)
    if res.status_code == 429:
        return EngineError("The usage limit was reached", 3600 if "day" in text or "daily" in text else 300)
    return EngineError(f"The service answered {res.status_code}", 120)


def _post(engine: str, url: str, headers: dict, body: dict) -> httpx.Response:
    try:
        res = httpx.post(url, headers=headers, json=body, timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise EngineError("The service could not be reached", 90) from exc
    if res.status_code != 200:
        raise _fail(engine, res)
    return res


def _pcm(data: bytes) -> np.ndarray:
    """A WAV file → mono samples at RATE."""
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("expected 16-bit audio")
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        rate, channels = w.getframerate(), w.getnchannels()
    if channels > 1:
        x = x[: len(x) // channels * channels].reshape(-1, channels).mean(axis=1)
    if rate != RATE:
        x = np.interp(np.arange(0, len(x), rate / RATE), np.arange(len(x)), x)
    return np.asarray(x, dtype=np.int16)


def _sarvam(text: str, name: str, lang: str, emotion: str, delta: tuple[int, int, int]) -> np.ndarray:
    speed = 1 + max(-30, min(30, delta[0])) / 100
    lively = {"neutral": 0.6, "serious": 0.45, "solemn": 0.45}.get(emotion, 0.8)
    res = _post("sarvam", "https://api.sarvam.ai/text-to-speech", {"api-subscription-key": _key("sarvam")},
                {"text": text, "language_code": "od-IN" if lang == "or" else f"{lang}-IN", "speaker": name, "model": get_settings().sarvam_tts_model,
                 "pace": round(speed, 2), "temperature": lively, "speech_sample_rate": RATE, "output_audio_codec": "wav", "enable_preprocessing": True})
    return _pcm(base64.b64decode(res.json()["audios"][0]))


def _gemini(text: str, name: str, lang: str, emotion: str, delta: tuple[int, int, int]) -> np.ndarray:
    voice, _, locale = name.partition("@")
    style = ["an audiobook narrator, natural and unhurried"]
    if locale in _ACCENT:
        style.append(_ACCENT[locale])
    if emotion in _FEEL:
        style.append(_FEEL[emotion][0])
    if abs(delta[0]) >= 7:
        style.append("a little faster than usual" if delta[0] > 0 else "slowly")
    res = _post("gemini", "https://generativelanguage.googleapis.com/v1beta/interactions", {"x-goog-api-key": _key("gemini")}, {
        "model": get_settings().gemini_tts_model, "store": False,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": text, "annotations": [{"type": "speech_metadata", "style": ", ".join(style)}]}]}],
        "response_format": {"type": "audio"}, "generation_config": {"speech_config": [{"voice": voice}]}})
    parts = [c for s in res.json().get("steps", []) if s.get("type") == "model_output" for c in s.get("content", []) if c.get("type") == "audio"]
    return _pcm(base64.b64decode(parts[-1]["data"]))


def _pieces(text: str, limit: int) -> list[str]:
    """Cut at sentence ends, then clauses, then spaces, so no piece is longer than `limit`."""
    out: list[str] = []
    while len(text) > limit:
        head = text[:limit]
        cut = max((m.end() for m in re.finditer(r"[.!?][\"”’)]*\s", head)), default=0) or max((m.end() for m in re.finditer(r"[,;:]\s", head)), default=0) or head.rfind(" ") + 1 or limit
        out.append(text[:cut].strip())
        text = text[cut:].strip()
    return [*out, text] if text else out


def _orpheus(text: str, name: str, lang: str, emotion: str, delta: tuple[int, int, int]) -> np.ndarray:
    cue = f"[{_FEEL[emotion][1]}] " if emotion in _FEEL else ""

    def one(piece: str) -> np.ndarray:
        res = _post("orpheus", f"{get_settings().groq_base_url}/audio/speech", {"Authorization": f"Bearer {_key('orpheus')}"},
                    {"model": get_settings().groq_tts_model, "voice": name, "input": cue + piece, "response_format": "wav"})
        return _pcm(res.content)

    with ThreadPoolExecutor(max_workers=3) as pool:
        clips = list(pool.map(one, _pieces(text, 200 - len(cue))))
    gap = np.zeros(int(RATE * 0.22), dtype=np.int16)
    return np.concatenate([x for i, c in enumerate(clips) for x in ((gap, _trim(c)) if i else (_trim(c),))])


# ─── Finishing ────────────────────────────────────────────────────────────────
_FRAME = RATE // 50  # 20 ms


def _loud(x: np.ndarray) -> np.ndarray:
    n = len(x) // _FRAME
    level = np.sqrt((x[: n * _FRAME].astype(np.float32).reshape(n, _FRAME) ** 2).mean(axis=1)) if n else np.zeros(0)
    return level > max(60.0, 0.06 * float(np.percentile(level, 95))) if n else np.zeros(0, dtype=bool)


def _trim(x: np.ndarray, lead: int = 3, tail: int = 12) -> np.ndarray:
    on = np.flatnonzero(_loud(x))
    return x[max(0, on[0] - lead) * _FRAME: (on[-1] + 1 + tail) * _FRAME] if len(on) else x


def align(x: np.ndarray, text: str) -> list[list]:
    """[[char offset, length, start ms, duration ms]] for each word. These engines give no timings, so the words are spread by length
    between the pauses that can be heard at the ends of sentences and clauses."""
    words = [(m.start(), m.group()) for m in re.finditer(r"\S+", text)]
    loud = _loud(x)
    on = np.flatnonzero(loud)
    if not words or not len(on):
        return []
    start, end = on[0] * 20.0, (on[-1] + 1) * 20.0
    edges = np.flatnonzero(np.diff(np.concatenate(([1], loud[on[0]: on[-1] + 1].astype(int), [1]))))
    pauses = [(start + a * 20.0, start + b * 20.0) for a, b in zip(edges[::2], edges[1::2]) if b - a >= 7]
    weight = np.cumsum([0] + [len(w) + 1.5 for _, w in words])
    at = start + (end - start) * weight / weight[-1]
    anchors = [(0, start, start)]  # (first word after it, silence begins, silence ends)
    free = 0
    for i, (_, w) in enumerate(words[:-1], 1):
        if not re.search(r"[.!?।॥;:,…][\"”’)]*$", w):
            continue
        reach = 0.12 * (end - start) + 250
        near = [(abs((a + b) / 2 - at[i]), k) for k, (a, b) in enumerate(pauses) if k >= free and abs((a + b) / 2 - at[i]) < reach]
        if near:
            k = min(near)[1]
            anchors.append((i, *pauses[k]))
            free = k + 1
    anchors.append((len(words), end, end))
    out = []
    for (i, _, t0), (j, t1, _) in zip(anchors, anchors[1:]):
        span = weight[j] - weight[i]
        for k in range(i, j):
            a = t0 + (t1 - t0) * (weight[k] - weight[i]) / span
            out.append([words[k][0], len(words[k][1]), int(a), int((t1 - t0) * (weight[k + 1] - weight[k]) / span)])
    return out


def _mp3(x: np.ndarray) -> bytes:
    enc = lameenc.Encoder()
    enc.set_bit_rate(64)
    enc.set_in_sample_rate(RATE)
    enc.set_channels(1)
    enc.set_quality(2)
    enc.silence()
    return bytes(enc.encode(x.tobytes()) + enc.flush())


def speak(voice: str, text: str, lang: str, emotion: str, delta: tuple[int, int, int], shown: str = "") -> tuple[bytes, list[list]]:
    """(MP3, word timings in ms). Raises EngineError, after which the engine rests."""
    engine, _, name = voice.partition(":")
    try:
        x = _trim({"sarvam": _sarvam, "gemini": _gemini, "orpheus": _orpheus}[engine](text, name, lang, emotion, delta))
        if len(x) < RATE // 5:
            raise EngineError("The service returned no speech", 60)
        _spoken.add(engine)
        return _mp3(x), align(x, shown or text)
    except EngineError as exc:
        _rest[engine] = (time.time() + exc.rest, str(exc))
        raise
    except (ValueError, KeyError, IndexError, TypeError, wave.Error, EOFError) as exc:
        _rest[engine] = (time.time() + 120, "The service sent an answer that could not be read")
        raise EngineError(_rest[engine][1], 120) from exc
