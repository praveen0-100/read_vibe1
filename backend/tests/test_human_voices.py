"""The human voices: who stands in for whom, what happens when a service fails, and the sentence-by-sentence reading of the free voices."""
import base64
import io
import wave

import httpx
import numpy as np
import pytest

from app.config import get_settings
from app.services import human_voices as hv
from app.services import languages, speechplan, tts

TA = "மழை மெதுவாகத் தொடங்கியது. யாரும் முதலில் கவனிக்கவில்லை!"


def tone(*spans, total=2.0):
    """Sound in the given (start, end) seconds, silence elsewhere."""
    t = np.arange(int(total * hv.RATE)) / hv.RATE
    x = np.zeros(len(t))
    for a, b in spans:
        x[(t >= a) & (t < b)] = 8000
    return (x * np.sin(2 * np.pi * 180 * t)).astype(np.int16)


def wav(x):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(hv.RATE)
        w.writeframes(x.tobytes())
    return buf.getvalue()


@pytest.fixture()
def keys(monkeypatch, tmp_path):
    s = get_settings()
    monkeypatch.setattr(s, "human_voices", True)
    monkeypatch.setattr(s, "storage_dir", tmp_path)
    for k in ("sarvam_api_key", "gemini_api_key", "groq_api_key"):
        monkeypatch.setattr(s, k, None)
    monkeypatch.setattr(hv, "_rest", {})

    async def free(text, voice, delivery, shown=None):
        return b"ID3free", tts._align(shown or text, [(i * 100, 90, w) for i, w in enumerate(text.split())]), "ms"

    monkeypatch.setattr(tts, "_edge", free)
    return s


def answer(monkeypatch, reply):
    sent = []

    def post(url, **kw):
        sent.append((url, kw["json"]))
        out = reply(url, kw["json"])
        return out if isinstance(out, httpx.Response) else httpx.Response(200, **out)

    monkeypatch.setattr(hv.httpx, "post", post)
    return sent


def test_a_native_narrator_of_the_same_gender_stands_in(keys, monkeypatch):
    keys.sarvam_api_key = "k"
    sent = answer(monkeypatch, lambda u, b: {"json": {"audios": [base64.b64encode(wav(tone((.1, .9), (1.2, 1.8)))).decode()]}})
    out = tts.synthesize(TA, "edge:ta-IN-ValluvarNeural")
    assert out["voice"] == "sarvam:vijay_ta_narration" and sent[0][1]["language_code"] == "ta-IN" and not out["notes"]
    assert base64.b64decode(out["audio"])[:1] == b"\xff" and len(out["words"]) == len(TA.split())
    tts.synthesize(TA, "edge:ta-IN-ValluvarNeural")
    assert next(e for e in hv.status() if e["id"] == "sarvam")["state"] == "on"
    assert len(sent) == 1                                                              # the second reading comes from the cache
    assert tts.synthesize(TA, "edge:ta-IN-ValluvarNeural", human=False)["voice"] == "edge:ta-IN-ValluvarNeural"


def test_running_out_of_quota_falls_back_and_rests(keys, monkeypatch):
    keys.gemini_api_key = "k"
    sent = answer(monkeypatch, lambda u, b: httpx.Response(429, json={"error": {"message": "limit"}}))
    out = tts.synthesize(TA, "edge:ta-IN-PallaviNeural")
    assert out["voice"] == "edge:ta-IN-PallaviNeural" and "usage limit" in out["notes"][0]
    tts.synthesize(TA + " மேலும்.", "edge:ta-IN-PallaviNeural")
    assert len(sent) == 1                                                              # not asked again while it rests
    assert next(e for e in hv.status() if e["id"] == "gemini")["state"] == "resting"


def test_a_garbled_answer_never_stops_the_reading(keys, monkeypatch):
    keys.gemini_api_key = "k"
    for reply in ({"json": {}}, {"json": {"steps": []}}, {"content": b"<html>"}):
        hv._rest.clear()
        answer(monkeypatch, lambda u, b, r=reply: r)
        assert tts.synthesize(TA, "edge:ta-IN-PallaviNeural")["voice"].startswith("edge:ta-IN")


def test_gemini_gets_the_words_untouched_and_the_direction_apart(keys, monkeypatch):
    keys.gemini_api_key = "k"
    sent = answer(monkeypatch, lambda u, b: {"json": {"steps": [{"type": "model_output", "content": [{"type": "audio", "data": base64.b64encode(wav(tone((.1, 1.8)))).decode()}]}]}})
    out = tts.synthesize("Is it raining?", "edge:en-IN-PrabhatNeural", "sad")
    part = sent[0][1]["input"][0]["content"][0]
    assert part["text"] == "Is it raining?" and "Indian English" in part["annotations"][0]["style"] and "sadly" in part["annotations"][0]["style"]
    assert out["voice"].startswith("gemini:Algieba")


def test_orpheus_takes_long_text_in_pieces_and_asks_for_its_terms(keys, monkeypatch):
    keys.groq_api_key = "k"
    text = "A short sentence here. " * 25
    sent = answer(monkeypatch, lambda u, b: {"content": wav(tone((.1, 1.8)))})
    assert tts.synthesize(text, "edge:en-US-AvaMultilingualNeural")["voice"] == "orpheus:hannah"
    assert all(len(b["input"]) <= 200 for _, b in sent) and " ".join(b["input"] for _, b in sorted(sent, key=lambda s: text.find(s[1]["input"]))).split()[:4] == text.split()[:4]
    hv._rest.clear()
    answer(monkeypatch, lambda u, b: httpx.Response(400, json={"error": {"message": "The model requires terms acceptance"}}))
    assert "terms" in tts.synthesize("Another line.", "edge:en-US-AvaMultilingualNeural")["notes"][0]


def test_languages_without_a_free_voice_get_one(keys):
    assert not next(l for l in languages.catalogue() if l["code"] == "pa")["has_voice"]
    keys.sarvam_api_key = "k"
    odia = next(l for l in languages.catalogue() if l["code"] == "or")
    assert odia["has_voice"] and {v["gender"] for v in odia["voices"]} == {"Female", "Male"}


def test_words_line_up_with_the_pause_between_sentences():
    words = hv.align(tone((.2, .8), (1.4, 1.9)), "One two three. Four five.")
    assert [w[0] for w in words] == [0, 4, 8, 15, 20]
    assert words[2][2] + words[2][3] <= 860 and 1340 <= words[3][2] <= 1460


def test_sentences_are_found_and_abbreviations_are_not():
    text = "Dr. Rao met J. K. Iyer at 3.5 km. “Really?” she asked. அது நல்லது. Yes!"
    assert [text[a:b] for a, b in speechplan.sentence_spans(text)] == ["Dr. Rao met J. K. Iyer at 3.5 km.", "“Really?”", "she asked.", "அது நல்லது. Yes!"]
    assert speechplan.sentence_spans("no full stop here") == [(0, 17)] and speechplan.sentence_spans("") == []


def test_breaths_differ_and_a_question_rests_longer():
    said = [speechplan.breath_ms(f"This is sentence number {i} of the page.", "And then it goes on and on.") for i in range(20)]
    assert len(set(said)) > 10 and min(said) >= 340 and max(said) <= 900
    mean = lambda mark: sum(speechplan.breath_ms(f"Did you hear sound number {i}{mark}", "She closed the door again.") for i in range(40)) / 40
    assert mean("?") > mean(".") + 80


def _spread(text):
    """Words 200 ms apart, and exactly 875 ms after every full stop, as the free voices do."""
    at, out = 100, []
    for w in text.split():
        out.append((at, 180, w.strip(".!?")))
        at += 180 + (875 if w[-1] in ".!?" else 20)
    return out


def test_free_voice_rests_differently_after_each_sentence(keys, monkeypatch):
    frame = bytes.fromhex("fff364c4") + bytes([1]) * 140

    async def edge(text, voice, delivery, shown=None):
        n = len(text.split())
        return frame * 200, tts._align(shown or text, _spread(text)), "ms"

    monkeypatch.setattr(tts, "_edge", edge)
    text = "The tide came in slowly. Nobody noticed at first! Did you hear that?"
    out = tts.synthesize(text, "edge:en-IN-NeerjaNeural", natural=True)
    words = out["words"]
    assert [text[o:o + n] for o, n, *_ in words] == [w.strip(".!?") for w in text.split()]
    rests = [words[i + 1][2] - words[i][2] - words[i][3] for i in (4, 8)]
    assert rests[0] != rests[1] and all(300 <= r <= 900 for r in rests)
    assert len(base64.b64decode(out["audio"])) % 144 == 0


def test_a_failed_request_is_asked_once_more(keys, monkeypatch):
    calls = []

    async def edge(text, voice, delivery, shown=None):
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("No audio was received")
        return bytes.fromhex("fff364c4") * 36, [[0, 3, 0, 20]], "ms"

    monkeypatch.setattr(tts, "_edge", edge)
    assert tts.synthesize("The rain came down hard. We ran all the way home.", "edge:en-IN-NeerjaNeural", natural=True)["words"]
    assert len(calls) == 2


def test_a_voice_that_is_away_is_replaced_by_one_of_its_kind(keys, monkeypatch):
    asked = []

    async def edge(text, voice, delivery, shown=None):
        asked.append(voice)
        if voice == "ta-IN-ValluvarNeural":
            raise RuntimeError("No audio was received")
        return b"ID3free", tts._align(shown or text, [(i * 100, 90, w) for i, w in enumerate(text.split())]), "ms"

    monkeypatch.setattr(tts, "_edge", edge)
    monkeypatch.setattr(tts, "_down", {})
    monkeypatch.setattr(tts, "_live_voices", lambda: [{"id": "edge:ta-SG-AnbuNeural", "gender": "Male", "lang": "ta"}])
    out = tts.synthesize(TA, "edge:ta-IN-ValluvarNeural")
    assert out["voice"] == "edge:ta-SG-AnbuNeural" and out["notes"]                   # a man reads on, in Tamil
    assert asked == ["ta-IN-ValluvarNeural"] * 2 + ["ta-SG-AnbuNeural"]
    tts.synthesize(TA + " மேலும்.", "edge:ta-IN-ValluvarNeural")
    assert asked.count("ta-IN-ValluvarNeural") == 2                                   # it is not kept waiting for again


def test_an_english_voice_hands_tamil_to_a_native_one(keys):
    out = tts.synthesize(TA, "edge:en-US-AvaMultilingualNeural")
    assert out["voice"].startswith("edge:ta-IN")
