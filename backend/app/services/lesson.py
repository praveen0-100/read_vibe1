"""Concept lessons: the AI analyses a text's concepts and explains each one simply, with a picture, a worked example and a
check question, then adds a narrated "video" script, a mind map and a multiple-choice quiz. Works offline (local engine)."""
from __future__ import annotations

import logging
import re

from ..models import Document
from . import ai, llm, nlp
from . import quizzes as quiz_svc

log = logging.getLogger(__name__)
_cache = ai._LRU()  # noqa: SLF001 - same bounded cache the other AI tools use

_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "concepts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "simple": {"type": "string"},
                    "analogy": {"type": "string"},
                    "example": {"type": "string"},
                    "takeaway": {"type": "string"},
                    "picture": {"type": "string"},
                    "kind": {"type": "string"},
                    "builds_on": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "simple", "analogy", "example", "takeaway", "picture", "kind", "builds_on"],
                "additionalProperties": False,
            },
        },
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "narration": {"type": "string"}, "picture": {"type": "string"}},
                "required": ["title", "narration", "picture"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["overview", "concepts", "scenes"],
    "additionalProperties": False,
}
_STYLES = ("orbit", "network", "wave", "crystal")


def _image(seed: str, i: int) -> dict:
    return {"seed": (seed or "idea")[:120], "style": _STYLES[i % len(_STYLES)]}


def _shape(data: dict, title: str) -> dict:
    concepts = []
    for i, c in enumerate((data.get("concepts") or [])[:10]):
        name = str(c.get("name", "")).strip()[:80]
        if not name:
            continue
        concepts.append({
            "id": f"c{i}", "name": name, "simple": str(c.get("simple", "")).strip()[:600], "analogy": str(c.get("analogy", "")).strip()[:400] or None,
            "example": str(c.get("example", "")).strip()[:500] or None, "takeaway": str(c.get("takeaway", "")).strip()[:240] or None,
            "kind": str(c.get("kind", "concept")).strip().lower()[:20] or "concept", "image": _image(str(c.get("picture") or name), i),
            "builds_on": [str(b)[:80] for b in (c.get("builds_on") or [])][:3],
        })
    scenes = []
    for i, s in enumerate((data.get("scenes") or [])[:12]):
        narration = str(s.get("narration", "")).strip()[:700]
        if narration:
            scenes.append({"id": f"s{i}", "title": str(s.get("title", "")).strip()[:90] or title, "narration": narration, "image": _image(str(s.get("picture") or s.get("title") or title), i + 1)})
    return {"overview": str(data.get("overview", "")).strip()[:900], "concepts": concepts, "scenes": scenes}


def _local(title: str, text: str, chapters) -> dict:
    corpus = [c[2] for c in chapters]
    phrases = nlp.key_phrases(text, 7, corpus)
    concepts = []
    for i, ph in enumerate(phrases):
        defs = nlp.find_definitions(ph, text, 1)
        sent = next((s for s in nlp.sentences(text) if re.search(rf"\b{re.escape(ph)}\b", s, re.I)), None)
        simple = defs[0] if defs else (sent or f"{ph.capitalize()} is one of the main ideas in “{title}”.")
        concepts.append({"name": ph.title() if len(ph.split()) < 3 else ph, "simple": simple, "analogy": "", "example": sent if sent and sent != simple else "",
                         "takeaway": "", "picture": ph, "kind": "concept", "builds_on": []})
    top = [s for _, _, s in nlp.rank_sentences(text)][:3]
    overview = " ".join(top) or f"This text is about {title}."
    scenes = [{"title": title, "narration": f"Let's look at {title}. {overview}"[:500], "picture": title}]
    scenes += [{"title": c["name"], "narration": f"{c['name']}. {c['simple']}"[:500], "picture": c["name"]} for c in concepts]
    scenes.append({"title": "Recap", "narration": "To recap: " + ", ".join(c["name"] for c in concepts[:5]) + "." if concepts else "That's the main idea.", "picture": f"{title} recap"})
    return {"overview": overview[:900], "concepts": concepts, "scenes": scenes}


def build(doc: Document, chapter_index: int | None) -> dict:
    key = ai._cache_key(doc, "lesson", chapter_index)  # noqa: SLF001
    if (hit := _cache.get(key)) is not None:
        return hit
    title, text, chapters = ai._scope(doc, chapter_index)  # noqa: SLF001
    engine = "local"
    shaped = None
    if llm.available():
        try:
            data = llm.complete_json(
                llm.READER_SYSTEM,
                f"Teach “{title}” to someone meeting it for the first time. Find the 5-8 concepts a reader must understand, in the order they build on each other. "
                "For each: `name` (at most 5 words), `simple` (a plain two-sentence explanation, no jargon), `analogy` (an everyday comparison), `example` (one concrete worked example from the text or in its spirit), "
                "`takeaway` (one sentence to remember), `picture` (a 3-6 word description of an image that would help), `kind` (definition, principle, process, example, cause, effect, claim or person), "
                "and `builds_on` (names of earlier concepts it depends on). Also write `overview` (3 sentences) and 6-9 `scenes` for a short narrated explainer video: "
                "an intro, one scene per main concept (2-3 spoken sentences each), and a recap. Use only what the text supports.\n\n"
                f"<text>\n{ai._trim(text, 6000)}\n</text>",  # noqa: SLF001
                _SCHEMA,
                max_tokens=5500,
            )
            shaped = _shape(data, title)
            if len(shaped["concepts"]) >= 2:
                engine = llm.provider_name()
            else:
                shaped = None
        except (llm.LLMUnavailable, KeyError, TypeError, AttributeError) as exc:
            log.info("lesson fallback: %s", exc)
    if shaped is None:
        shaped = _shape(_local(title, text, chapters), title)
    mcq = quiz_svc.generate(doc, chapter_index, 6, "medium", "", ["multiple_choice", "true_false"])
    result = {"title": title, **shaped, "mindmap": ai.mind_map(doc, chapter_index), "quiz": {"title": mcq["title"], "questions": mcq["questions"]}, "engine": engine}
    _cache.set(key, result)
    return result
