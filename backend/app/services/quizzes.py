"""Quiz authoring: the AI writes a quiz from a document, changes it from a plain-language prompt, or the user edits it by hand.

Every function works with no API keys: the local engine (`nlp.quiz`) writes the questions, and the prompt editor understands a
small set of commands (add questions, remove a question, shuffle). Anything it can't do says so instead of guessing.
"""
from __future__ import annotations

import logging
import random
import re

from ..models import Document
from . import ai, llm, nlp

log = logging.getLogger(__name__)

TYPES = ("multiple_choice", "true_false", "short_answer")
MAX_QUESTIONS = 40

_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": list(TYPES)},
                    "question": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                    "correct": {"type": "integer"},
                    "explanation": {"type": "string"},
                    "answer": {"type": "string"},
                },
                "required": ["type", "question", "options", "correct", "explanation", "answer"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "questions"],
    "additionalProperties": False,
}


class QuizError(ValueError):
    """A request the quiz editor can't carry out; the message is shown to the user."""


def clean_questions(raw) -> list[dict]:
    """Make any list of question-like dicts safe to store and to show: right shape, valid answer index, stable ids."""
    out: list[dict] = []
    for q in (raw or [])[:MAX_QUESTIONS]:
        if not isinstance(q, dict):
            continue
        text = str(q.get("question", "")).strip()[:1000]
        if not text:
            continue
        kind = q.get("type") if q.get("type") in TYPES else "multiple_choice"
        explanation = str(q.get("explanation") or "").strip()[:1500]
        item: dict = {"type": kind, "question": text, "explanation": explanation}
        if kind == "short_answer":
            answer = str(q.get("answer") or "").strip()[:1500]
            item.update({"options": [], "correct": -1, "answer": answer, "keywords": nlp.content_words(answer)[:8]})
        else:
            options = ["True", "False"] if kind == "true_false" else [str(o).strip()[:300] for o in (q.get("options") or []) if str(o).strip()][:6]
            if len(options) < 2:
                continue
            try:
                correct = int(q.get("correct", 0))
            except (TypeError, ValueError):
                correct = 0
            item.update({"options": options, "correct": min(max(correct, 0), len(options) - 1), "answer": ""})
        out.append(item)
    for i, q in enumerate(out, 1):
        q["id"] = i
    return out


def _level_note(difficulty: str) -> str:
    return {"easy": "Keep the questions easy: recall of main ideas.", "hard": "Make the questions hard: application, comparison and the reasons behind ideas; make the wrong options plausible."}.get(difficulty, "Mix easy and medium questions.")


def generate(doc: Document, chapter_index: int | None, count: int, difficulty: str = "medium", focus: str = "", kinds: list[str] | None = None,
             passages: str | None = None) -> dict:
    """A new quiz from a document, one chapter, or only the given `passages` of it. Returns {title, questions, engine}."""
    title, text, chapters = ai._scope(doc, chapter_index)  # noqa: SLF001 - shared scope rules with the other AI tools
    text = passages or text
    kinds = [k for k in (kinds or []) if k in TYPES] or list(TYPES)
    if llm.available():
        try:
            data = llm.complete_json(
                llm.READER_SYSTEM,
                f"Write a {count}-question quiz on “{title}”. Use only these question types: {', '.join(kinds)}. "
                "Multiple choice has 4 options; true_false uses options ['True','False']; short_answer has empty options, correct -1 and a model answer in 'answer'. "
                "'correct' is the zero-based index of the right option. 'explanation' says why, citing the text. "
                f"{_level_note(difficulty)} " + (f"Focus on: {focus.strip()[:300]}. " if focus.strip() else "")
                + f"Give the quiz a short title.\n\n<text>\n{ai._trim(text, 7000)}\n</text>",  # noqa: SLF001
                _SCHEMA,
                max_tokens=6000,
            )
            qs = clean_questions(data.get("questions"))
            if qs:
                return {"title": str(data.get("title") or f"Quiz · {title}")[:200], "questions": qs, "engine": llm.provider_name()}
        except (llm.LLMUnavailable, KeyError, TypeError, AttributeError) as exc:
            log.info("quiz generation fallback: %s", exc)
    local = nlp.quiz(text, count, corpus=[c[2] for c in chapters])
    qs = clean_questions(local["questions"])
    if "multiple_choice" in kinds and len(kinds) == 1:
        qs = [q for q in qs if q["type"] == "multiple_choice"] or qs
    return {"title": f"Quiz · {title}"[:200], "questions": qs, "engine": "local"}


_ADD = re.compile(r"\b(?:add|append|include|give me|write|create|generate|more)\b\D{0,12}(\d{1,2})\b", re.I)
_REMOVE = re.compile(r"\b(?:remove|delete|drop|cut)\b\D{0,20}?(?:question|q)\s*#?(\d{1,2})\b", re.I)


def revise(doc: Document | None, questions: list[dict], prompt: str) -> dict:
    """Change an existing quiz from a prompt such as "make it harder", "add 3 true/false questions" or "remove question 2"."""
    prompt = prompt.strip()
    if not prompt:
        raise QuizError("Tell the AI what to change.")
    if llm.available():
        try:
            import json  # noqa: PLC0415

            ground = ""
            if doc is not None:
                _, text, _ = ai._scope(doc, None)  # noqa: SLF001
                ground = f"\n\n<source_text>\n{ai._trim(text, 5000)}\n</source_text>"  # noqa: SLF001
            data = llm.complete_json(
                llm.READER_SYSTEM,
                "Here is a quiz as JSON. Apply the instruction and return the COMPLETE updated quiz in the same format. "
                "Keep questions the instruction doesn't touch exactly as they are. Never exceed 40 questions. "
                "Multiple choice needs 2-6 options and a zero-based 'correct'; true_false uses ['True','False']; short_answer has empty options and correct -1.\n\n"
                f"Instruction: {prompt[:600]}\n\n<quiz>\n{json.dumps(questions)[:14000]}\n</quiz>{ground}",
                _SCHEMA,
                max_tokens=6000,
            )
            qs = clean_questions(data.get("questions"))
            if qs:
                return {"questions": qs, "engine": llm.provider_name(), "title": str(data.get("title") or "")[:200] or None}
        except (llm.LLMUnavailable, KeyError, TypeError, AttributeError) as exc:
            log.info("quiz revise fallback: %s", exc)

    # local engine: a few plain commands
    if m := _REMOVE.search(prompt):
        n = int(m.group(1))
        if not 1 <= n <= len(questions):
            raise QuizError(f"There is no question {n}; this quiz has {len(questions)}.")
        return {"questions": clean_questions([q for i, q in enumerate(questions, 1) if i != n]), "engine": "local", "title": None}
    if re.search(r"\bshuffle|reorder|randomi[sz]e|mix\b", prompt, re.I):
        shuffled = questions[:]
        random.shuffle(shuffled)
        return {"questions": clean_questions(shuffled), "engine": "local", "title": None}
    if doc is not None and (m := _ADD.search(prompt)):
        n = min(int(m.group(1)), 10)
        _, text, chapters = ai._scope(doc, None)  # noqa: SLF001
        have = {q["question"] for q in questions}
        fresh = [q for q in clean_questions(nlp.quiz(text, n + len(questions), seed=random.randint(1, 10_000), corpus=[c[2] for c in chapters])["questions"]) if q["question"] not in have][:n]
        if not fresh:
            raise QuizError("The offline engine couldn't find new questions to add. Connect an AI provider in Settings for more.")
        return {"questions": clean_questions(questions + fresh), "engine": "local", "title": None}
    raise QuizError("Without an AI provider I can only add questions (“add 3 questions”), remove one (“remove question 2”) or shuffle. Add a provider key in Settings for open-ended edits, or edit the quiz by hand.")
