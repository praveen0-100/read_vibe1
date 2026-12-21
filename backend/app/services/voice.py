"""Natural-voice editing for research prose.

Drafts, whether written by a person or by a model, drift toward stock phrasing, even sentence lengths and a transition at the
front of every sentence. This module finds those habits (`analyze`) and edits them out (`polish`) without changing what the
text claims: every citation marker, number and technical term has to survive, or the edit is rejected.

It is a style editor. The score it reports measures readability and specificity, not what any AI-detector will say, and it
makes no promise about detectors. Venues that require disclosure of AI assistance still do (see `submission.disclosure`).
"""
from __future__ import annotations

import logging
import re
import statistics

from . import llm, nlp

log = logging.getLogger("readvibe.voice")

# (pattern, replacement) — None replacement means "delete the phrase". Order matters: longer phrases first.
STOCK: list[tuple[str, str | None]] = [
    (r"it is (?:important|worth|essential|crucial|necessary) to (?:note|mention|highlight|emphasi[sz]e|recognise|recognize) that,?", None),
    (r"it (?:should|must) be (?:noted|mentioned|emphasi[sz]ed) that,?", None),
    (r"it goes without saying that,?", None),
    (r"in today'?s (?:fast-paced|digital|modern|rapidly (?:evolving|changing)|ever-changing|interconnected) (?:world|era|landscape|age|society)", "today"),
    (r"in the (?:ever-evolving|ever-changing|rapidly evolving) (?:landscape|world|field) of", "in"),
    (r"(?:plays?|played|playing) a (?:crucial|pivotal|vital|key|significant|critical|important) role in", "matters for"),
    (r"in the realm of", "in"),
    (r"a testament to", "evidence of"),
    (r"(?:a|the) (?:rich )?tapestry of", "a range of"),
    (r"navigat(?:e|es|ing) the complexit(?:y|ies) of", "dealing with"),
    (r"(?:shed|sheds|shedding) light on", "clarify"),
    (r"delv(?:e|es|ed|ing) (?:deeper )?into", "examine"),
    (r"a myriad of", "many"),
    (r"a (?:wide|broad) (?:array|range|spectrum) of", "many"),
    (r"in order to", "to"),
    (r"due to the fact that", "because"),
    (r"(?:with|having) that (?:being )?said,?", None),
    (r"at the end of the day,?", None),
    (r"when it comes to", "for"),
    (r"paradigm shift", "shift"),
    (r"game[- ]chang(?:er|ing)", "significant"),
    (r"unlock(?:s|ed|ing)? the (?:full )?potential of", "build on"),
    (r"(?:ever-)(?:evolving|changing|growing)", "changing"),
    (r"in conclusion,?", None),
    (r"to sum up,?", None),
    (r"all things considered,?", None),
]
_VERB_FORMS = {"leverage": "use", "leverages": "uses", "leveraged": "used", "leveraging": "using",
               "utilise": "use", "utilises": "uses", "utilised": "used", "utilising": "using",
               "utilize": "use", "utilizes": "uses", "utilized": "used", "utilizing": "using",
               "underscore": "stress", "underscores": "stresses", "underscored": "stressed", "underscoring": "stressing"}
_OVERUSED = {"crucial", "pivotal", "multifaceted", "holistic", "seamless", "seamlessly", "comprehensive", "robust", "intricate", "noteworthy",
             "transformative", "groundbreaking", "cutting-edge", "state-of-the-art", "vital", "paramount", "tapestry", "landscape", "realm", "synergy"}
_TRANSITIONS = ("furthermore", "moreover", "additionally", "in addition", "consequently", "therefore", "thus", "hence", "overall", "notably")
_CITE = re.compile(r"\[\d+(?:\s*[,–\-]\s*\d+)*\]|\([A-Z][A-Za-z\-']+(?: et al\.?)?,? (?:19|20)\d\d[a-z]?\)")
_PASSIVE = re.compile(r"\b(?:is|are|was|were|been|being|be)\s+(?:\w+ly\s+)?\w+(?:ed|en)\b(?:\s+by\b)?", re.I)
_SYLL = re.compile(r"[aeiouy]+")


def _syllables(word: str) -> int:
    word = word.lower()
    n = len(_SYLL.findall(word))
    if word.endswith("e") and n > 1:
        n -= 1
    return max(1, n)


def _stock_hits(text: str) -> list[dict]:
    hits = []
    for pat, rep in STOCK:
        for m in re.finditer(rf"\b{pat}", text, re.I):
            hits.append({"kind": "stock phrase", "text": m.group(0).strip(), "suggestion": rep if rep else "cut it", "at": m.start()})
    for m in re.finditer(r"\b(" + "|".join(sorted(_VERB_FORMS, key=len, reverse=True)) + r")\b", text, re.I):
        hits.append({"kind": "stock phrase", "text": m.group(0), "suggestion": _VERB_FORMS[m.group(0).lower()], "at": m.start()})
    return sorted(hits, key=lambda h: h["at"])


def analyze(text: str) -> dict:
    sents = [s for para in nlp.paragraphs(text) for s in nlp.sentences(para)]
    toks = nlp.words(text)
    n_words, n_sents = len(toks), len(sents)
    if n_words < 40 or n_sents < 3:
        return {"words": n_words, "sentences": n_sents, "score": None, "label": "Too short to assess", "metrics": {}, "issues": [],
                "note": "Write at least a few sentences to see a style report."}
    lens = [len(nlp.words(s)) for s in sents]
    mean = statistics.fmean(lens)
    cv = statistics.pstdev(lens) / mean if mean else 0.0

    # lexical variety over 100-word windows (robust to length, unlike a raw type/token ratio)
    windows = [toks[i : i + 100] for i in range(0, max(1, n_words - 99), 50)] or [toks]
    ttr = statistics.fmean(len(set(w)) / len(w) for w in windows)

    openers = [(nlp.words(s) or [""])[0] for s in sents]
    streak, worst, run_word = 1, 1, ""
    for i in range(1, len(openers)):
        streak = streak + 1 if openers[i] == openers[i - 1] and openers[i] else 1
        if streak > worst:
            worst, run_word = streak, openers[i]
    trans = sum(1 for s in sents if s.lower().lstrip("(\"' ").startswith(_TRANSITIONS))
    passive = sum(1 for s in sents if _PASSIVE.search(s)) / n_sents
    overused = [w for w in toks if w in _OVERUSED]
    specific = (len(re.findall(r"\d", text)) and len(re.findall(r"\b\d+(?:\.\d+)?\b", text))) + len(_CITE.findall(text))
    specificity = 100 * specific / n_words
    grade = 0.39 * mean + 11.8 * (sum(_syllables(w) for w in toks) / n_words) - 15.59

    issues = _stock_hits(text)
    for w in sorted(set(overused)):
        c = overused.count(w)
        if c >= 2 or w in ("tapestry", "realm", "multifaceted", "pivotal"):
            issues.append({"kind": "overused word", "text": w, "suggestion": "say what it is concretely", "at": text.lower().find(w)})
    if worst >= 3:
        issues.append({"kind": "repeated opener", "text": f"{worst} sentences in a row begin with “{run_word}”", "suggestion": "start some with the subject, a result or a condition", "at": 0})
    if trans / n_sents > 0.25:
        issues.append({"kind": "transition overload", "text": f"{trans} of {n_sents} sentences open with a connective", "suggestion": "let the order of ideas carry the link", "at": 0})
    if cv < 0.3:
        issues.append({"kind": "even rhythm", "text": f"sentence lengths vary little (avg {mean:.0f} words)", "suggestion": "mix short, plain sentences with longer ones", "at": 0})
    long_s = [s for s, l in zip(sents, lens) if l > 38]
    for s in long_s[:3]:
        issues.append({"kind": "very long sentence", "text": s[:140] + ("…" if len(s) > 140 else ""), "suggestion": "split at the semicolon or the second clause", "at": text.find(s[:30])})
    if passive > 0.45:
        issues.append({"kind": "passive voice", "text": f"{round(passive * 100)}% of sentences are passive", "suggestion": "name the actor where it matters", "at": 0})
    if specificity < 0.6 and n_words > 120:
        issues.append({"kind": "light on specifics", "text": "few numbers or citations for this much text", "suggestion": "add the figure, the study or the case behind each claim", "at": 0})

    stock_n = sum(1 for i in issues if i["kind"] == "stock phrase")
    score = 100
    score -= min(30, stock_n * 5)
    score -= 0 if cv >= 0.4 else 8 if cv >= 0.3 else 16
    score -= min(10, 4 * max(0, worst - 2))
    score -= 8 if trans / n_sents > 0.25 else 0
    score -= 8 if ttr < 0.55 else 0
    score -= 6 if passive > 0.45 else 0
    score -= 6 if specificity < 0.6 and n_words > 120 else 0
    score -= min(8, len([i for i in issues if i["kind"] == "overused word"]) * 2)
    score = max(5, min(100, score))
    label = "Reads naturally" if score >= 80 else "A few stock habits" if score >= 60 else "Needs a human pass"
    return {
        "words": n_words, "sentences": n_sents, "score": score, "label": label,
        "metrics": {
            "avg_sentence_words": round(mean, 1), "rhythm_variation": round(cv, 2), "lexical_variety": round(ttr, 2),
            "passive_share": round(passive, 2), "transition_openers": trans, "specifics_per_100_words": round(specificity, 1),
            "reading_grade": round(max(0, grade), 1),
        },
        "issues": [{k: v for k, v in i.items() if k != "at"} for i in issues[:40]],
        "note": "A readability and specificity score for your own use. It does not predict what any AI-detector will say.",
    }


# ─── Local polish ─────────────────────────────────────────────────────────────
def _fix_case(text: str) -> str:
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"(^|[.!?]\s+|\n\n)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text.strip()


def _local_polish(text: str) -> str:
    out = text
    for pat, rep in STOCK:
        out = re.sub(rf"\b{pat}", lambda m, r=rep: (r if r is None else r.capitalize() if m.group(0)[0].isupper() else r) or "", out, flags=re.I)
    out = re.sub(r"\b(" + "|".join(sorted(_VERB_FORMS, key=len, reverse=True)) + r")\b",
                 lambda m: _VERB_FORMS[m.group(0).lower()].capitalize() if m.group(0)[0].isupper() else _VERB_FORMS[m.group(0).lower()], out, flags=re.I)
    paras = []
    for para in nlp.paragraphs(out):
        sents = nlp.sentences(para)
        seen = 0
        fixed = []
        for s in sents:
            # keep the first connective in a paragraph, drop the rest: they are padding more often than logic
            m = re.match(r"^(furthermore|moreover|additionally|in addition|consequently|notably),?\s+", s, re.I)
            if m:
                seen += 1
                if seen > 1:
                    s = s[m.end():]
            if len(s.split()) > 38 and ";" in s:
                s = re.sub(r";\s+", ". ", s, count=1)
            fixed.append(s)
        paras.append(" ".join(fixed))
    return _fix_case("\n\n".join(paras))


def _preserved(before: str, after: str) -> bool:
    cites = lambda t: sorted(re.findall(r"\[\d+(?:\s*[,–\-]\s*\d+)*\]", t))
    nums = lambda t: sorted(re.findall(r"\b\d+(?:\.\d+)?%?", t))
    if cites(before) != cites(after) or nums(before) != nums(after):
        return False
    return 0.6 <= len(after.split()) / max(1, len(before.split())) <= 1.4


VOICE_SYSTEM = (
    "You are a careful copy-editor for research writing. You revise a scholar's draft so it reads like a thoughtful human wrote it: "
    "concrete, plain-spoken and varied. You never add facts, numbers, citations or claims, and you never remove any."
)


def polish(text: str, *, style_notes: str = "", level: str = "standard", topic: str = "") -> tuple[str, str]:
    """Returns (edited_text, engine). Falls back to the rule-based editor when no model is available or the edit changes content."""
    if not text.strip():
        return text, "none"
    if llm.available():
        strength = {"light": "Make only light edits: remove stock phrases and fix rhythm.",
                    "standard": "Remove stock phrases, vary sentence length, and rewrite sentences that read as generic filler.",
                    "deep": "Rewrite for voice: reorder ideas where it reads better, cut padding, and prefer specific verbs and concrete detail already in the text."}[level]
        prompt = (
            f"Topic: {topic}\n{strength}\nRules:\n"
            "- Keep every [n] citation marker and every number exactly as written, attached to the same claim.\n"
            "- Keep all technical terms and the author's meaning. Add nothing new.\n"
            "- Mix short and long sentences. Do not start consecutive sentences with the same word or with a connective like Furthermore/Moreover.\n"
            "- Avoid stock phrasing: 'delve into', 'plays a crucial role', 'it is important to note', 'in today's world', 'tapestry', 'landscape', "
            "'leverage', 'paradigm shift', 'in conclusion'. Avoid lists of exactly three adjectives or nouns by habit.\n"
            "- Use hedges (may, suggests) only where the evidence is genuinely uncertain.\n"
            + (f"- Author's voice notes: {style_notes}\n" if style_notes else "")
            + "Return only the revised text, keeping paragraph breaks.\n\n<draft>\n" + text + "\n</draft>"
        )
        try:
            edited = llm.complete_text(VOICE_SYSTEM, [{"role": "user", "content": prompt}], max_tokens=6000).strip()
            edited = re.sub(r"^<?/?draft>?\s*|\s*</draft>$", "", edited).strip()
            if edited and _preserved(text, edited):
                return edited, "ai"
            log.info("voice polish rejected: citations/numbers/length changed")
        except llm.LLMUnavailable as exc:
            log.info("voice fallback: %s", exc)
    return _local_polish(text), "local"
