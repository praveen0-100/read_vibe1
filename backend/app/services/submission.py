"""From finished draft to submission: venue checklist, simulated peer review, cover letter and disclosure statement.

Venue limits are typical values for each kind of venue, shown as such. The author must confirm them against the target venue's
own guidelines before submitting.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime

from . import llm, nlp, voice

log = logging.getLogger("readvibe.submission")

VENUES = {
    "journal": {"label": "General journal article", "abstract": (150, 250), "refs": 25, "keywords": (4, 6), "words": (4000, 9000)},
    "ieee_conf": {"label": "IEEE conference paper", "abstract": (150, 200), "refs": 15, "keywords": (3, 6), "words": (3000, 6500)},
    "ieee_journal": {"label": "IEEE journal / Transactions", "abstract": (150, 250), "refs": 30, "keywords": (4, 8), "words": (6000, 11000)},
    "elsevier": {"label": "Elsevier journal", "abstract": (100, 250), "refs": 25, "keywords": (1, 7), "words": (4000, 9000)},
    "springer": {"label": "Springer journal", "abstract": (150, 250), "refs": 25, "keywords": (4, 6), "words": (4000, 9000)},
    "acm": {"label": "ACM conference / journal", "abstract": (100, 250), "refs": 20, "keywords": (3, 8), "words": (4000, 9000)},
    "thesis": {"label": "Thesis or dissertation chapter", "abstract": (150, 350), "refs": 40, "keywords": (3, 8), "words": (6000, 20000)},
    "review": {"label": "Review / survey article", "abstract": (150, 300), "refs": 50, "keywords": (4, 8), "words": (6000, 12000)},
}

MANUAL = [
    ("ethics", "Ethics approval or exemption stated (if people, animals or personal data are involved)"),
    ("data", "Data and code availability statement written"),
    ("coi", "Conflict-of-interest statement written"),
    ("funding", "Funding and acknowledgements written"),
    ("contrib", "Author contributions listed (e.g. CRediT roles)"),
    ("orcid", "ORCID iD and affiliations confirmed for every author"),
    ("figures", "Figures and tables numbered, captioned and referenced in the text"),
    ("template", "Venue template and reference style applied in the final file"),
]

_CITE_NUM = re.compile(r"\[(\d+(?:\s*[,–\-]\s*\d+)*)\]")


def _cited_numbers(text: str) -> set[int]:
    out: set[int] = set()
    for m in _CITE_NUM.finditer(text):
        for part in re.split(r"\s*,\s*", m.group(1)):
            if re.search(r"[–\-]", part):
                a, b = (int(x) for x in re.split(r"\s*[–\-]\s*", part)[:2])
                out.update(range(a, min(b, a + 60) + 1))
            else:
                out.add(int(part))
    return out


def _item(id_: str, label: str, status: str, detail: str, **extra) -> dict:
    return {"id": id_, "label": label, "status": status, "detail": detail, **extra}


def readiness(project, venue_key: str, checks: dict, integrity: dict | None, keywords: list[str]) -> dict:
    v = VENUES.get(venue_key) or VENUES["journal"]
    sections = project.sections or {}
    text_of = lambda k: ((sections.get(k) or {}).get("content") or "").strip()
    full = "\n\n".join(text_of(k) for k in ("abstract", "introduction", "literature_review", "methodology", "results", "conclusion"))
    words = len(full.split())
    abstract_words = len(text_of("abstract").split())
    included = [r for r in project.references if r.included]
    items: list[dict] = []

    empty = [t for k, t in (("abstract", "Abstract"), ("introduction", "Introduction"), ("literature_review", "Literature Review"),
                            ("methodology", "Methodology"), ("results", "Results"), ("conclusion", "Conclusion")) if not text_of(k)]
    items.append(_item("sections", "Every section is drafted", "pass" if not empty else "fail", "All six sections have text." if not empty else "Missing: " + ", ".join(empty) + ".", step="draft"))
    lo, hi = v["abstract"]
    items.append(_item("abstract", f"Abstract is {lo}–{hi} words", "todo" if not abstract_words else "pass" if lo <= abstract_words <= hi else "warn",
                       f"{abstract_words} words." if abstract_words else "No abstract yet.", step="draft"))
    lo, hi = v["words"]
    items.append(_item("length", f"Length is {lo:,}–{hi:,} words", "todo" if not words else "pass" if lo <= words <= hi else "warn",
                       f"{words:,} words in the body." + (" Most venues expect more depth." if words and words < lo else " Check the word limit." if words > hi else ""), step="draft"))
    items.append(_item("refs", f"At least {v['refs']} references", "pass" if len(included) >= v["refs"] else "warn" if len(included) >= v["refs"] // 2 else "fail",
                       f"{len(included)} included.", step="sources"))
    recent = [r for r in included if r.year and r.year >= datetime.now().year - 5]
    if included:
        share = len(recent) / len(included)
        items.append(_item("recent", "Most references are from the last five years", "pass" if share >= 0.5 else "warn", f"{round(share * 100)}% are recent.", step="sources"))
    with_doi = sum(1 for r in included if r.doi)
    if included:
        items.append(_item("doi", "References carry DOIs where they exist", "pass" if with_doi / len(included) >= 0.6 else "warn", f"{with_doi} of {len(included)} have a DOI.", step="citations"))

    cited = _cited_numbers(full)
    dangling = sorted(n for n in cited if n > len(included) or n < 1)
    unused = [i for i in range(1, len(included) + 1) if i not in cited]
    items.append(_item("cite_valid", "Every in-text citation points to a reference", "fail" if dangling else "pass" if cited else "todo",
                       f"Citation(s) {', '.join(f'[{n}]' for n in dangling[:5])} have no matching reference." if dangling else f"{len(cited)} distinct reference(s) cited." if cited else "No numbered citations found yet.", step="draft"))
    items.append(_item("cite_used", "Every included reference is cited", "pass" if not unused and included else "warn" if unused else "todo",
                       f"{len(unused)} not cited yet." if unused else "All cited.", step="citations"))
    uncited = len(nlp.uncited_claims(full)) if full else 0
    items.append(_item("claims", "Factual claims carry a citation", "pass" if uncited == 0 and full else "warn" if full else "todo",
                       f"{uncited} sentence(s) look like claims without a citation." if uncited else "No unsupported claims detected.", step="integrity"))

    if integrity:
        sim = integrity["similarity"]
        items.append(_item("integrity", "Similarity screening run and under 15%", "pass" if sim < 15 else "warn" if sim < 25 else "fail",
                           f"{sim}% similarity on {integrity['checked_at'][:10]} against {integrity['sources_checked']} sources.", step="integrity"))
    else:
        items.append(_item("integrity", "Similarity screening run and under 15%", "todo", "Not run yet.", step="integrity"))

    if full:
        va = voice.analyze(full)
        if va["score"] is not None:
            items.append(_item("voice", "Prose reads naturally (style score 70+)", "pass" if va["score"] >= 70 else "warn", f"Style score {va['score']}: {va['label'].lower()}.", step="draft"))
    lo, hi = v["keywords"]
    items.append(_item("keywords", f"{lo}–{hi} keywords chosen", "pass" if lo <= len(keywords) <= hi else "warn" if keywords else "todo",
                       f"{len(keywords)} keyword(s)." if keywords else "None chosen yet.", step="publish"))
    for id_, label in MANUAL:
        items.append(_item(id_, label, "pass" if checks.get(id_) else "todo", "Confirmed by you." if checks.get(id_) else "Tick when done.", manual=True))

    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("pass", "warn", "fail", "todo")}
    auto = [i for i in items if not i.get("manual")]
    score = round(100 * (sum(1 for i in items if i["status"] == "pass") + 0.4 * counts["warn"]) / len(items))
    return {"venue": venue_key if venue_key in VENUES else "journal", "venue_label": v["label"], "items": items, "counts": counts, "score": score,
            "ready": counts["fail"] == 0 and counts["todo"] == 0 and counts["warn"] <= 2, "automatic_checks": len(auto),
            "note": "Limits are typical for this kind of venue. Confirm them against the venue's author guidelines."}


def suggest_keywords(project) -> list[str]:
    text = " ".join(((project.sections or {}).get(k) or {}).get("content", "") for k in ("abstract", "introduction", "conclusion"))
    text += " " + project.topic + " " + " ".join(r.title for r in project.references if r.included)
    return [k.title() if k.islower() else k for k in nlp.key_phrases(text, 8)]


# ─── Simulated peer review ────────────────────────────────────────────────────
_REVIEW_SCHEMA = {
    "type": "object",
    "properties": {"reviewers": {"type": "array", "items": {"type": "object", "properties": {
        "role": {"type": "string"}, "recommendation": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}}, "concerns": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}}}, "required": ["role", "recommendation", "strengths", "concerns", "questions"]}}},
    "required": ["reviewers"],
}


def _local_review(project, ready: dict) -> list[dict]:
    secs = project.sections or {}
    get = lambda k: ((secs.get(k) or {}).get("content") or "")
    methods, results, intro = get("methodology"), get("results"), get("introduction")
    included = [r for r in project.references if r.included]
    strengths, concerns, questions = [], [], []
    if len(included) >= 15:
        strengths.append(f"The paper builds on a broad base of {len(included)} sources.")
    if get("literature_review"):
        strengths.append("There is a dedicated literature review that frames the work.")
    if re.search(r"research question|we ask|this paper (?:addresses|examines)", intro, re.I):
        strengths.append("The introduction states what the paper sets out to answer.")
    if len(methods.split()) < 150:
        concerns.append("The methodology is brief. A reader could not replicate the procedure from it.")
        questions.append("What exactly were the search or sampling strategy, inclusion criteria and analysis steps?")
    if not re.search(r"\d", results):
        concerns.append("The results contain no figures or numbers, so the claims cannot be weighed.")
        questions.append("Which quantitative or qualitative evidence supports each main finding?")
    if not re.search(r"limitation", get("conclusion") + results + methods, re.I):
        concerns.append("Limitations are not discussed explicitly.")
        questions.append("What are the main threats to validity, and how were they handled?")
    if len(included) < 15:
        concerns.append("The reference base is thin for a paper of this scope.")
    if not re.search(r"novel|contribut|gap|first", intro + get("abstract"), re.I):
        concerns.append("The contribution over prior work is not stated clearly.")
        questions.append("What is new here compared with the closest existing studies?")
    for i in ready["items"]:
        if i["id"] == "claims" and i["status"] == "warn":
            concerns.append(i["detail"])
    rec = "Accept with minor revisions" if len(concerns) <= 1 else "Major revision" if len(concerns) <= 4 else "Reject and resubmit"
    return [
        {"role": "Methodologist", "recommendation": rec, "strengths": strengths[:3] or ["The topic is clearly scoped."],
         "concerns": [c for c in concerns if re.search(r"method|limitation|sampl|replicat", c, re.I)][:3] or concerns[:2], "questions": questions[:3]},
        {"role": "Domain expert", "recommendation": rec, "strengths": strengths[:2] or ["The topic is timely."],
         "concerns": [c for c in concerns if re.search(r"contribution|reference|base", c, re.I)][:3] or concerns[-2:], "questions": questions[-2:]},
    ]


def simulate_review(project, ready: dict) -> dict:
    local = _local_review(project, ready)
    if llm.available():
        secs = project.sections or {}
        body = "\n\n".join(f"## {k}\n{((secs.get(k) or {}).get('content') or '')[:2200]}" for k in ("abstract", "introduction", "methodology", "results", "conclusion"))
        try:
            data = llm.complete_json(
                "You are a rigorous but fair journal peer reviewer. Review only what is written; do not invent content.",
                f"Paper: {project.title}\nTopic: {project.topic}\n\n{body}\n\nWrite two independent reviews (a methodologist and a domain expert). "
                "Each has a recommendation (Accept / Minor revision / Major revision / Reject), 2-3 strengths, 3-5 specific concerns citing the part of the paper, and 2-4 questions for the authors.",
                _REVIEW_SCHEMA, max_tokens=2600)
            if data.get("reviewers"):
                return {"reviewers": data["reviewers"][:3], "engine": "ai"}
        except llm.LLMUnavailable as exc:
            log.info("review fallback: %s", exc)
    return {"reviewers": local, "engine": "local"}


# ─── Letters and statements ───────────────────────────────────────────────────
def cover_letter(project, author: str, venue_name: str, notes: str = "") -> tuple[str, str]:
    abstract = ((project.sections or {}).get("abstract") or {}).get("content", "").strip()
    keywords = suggest_keywords(project)[:5]
    if llm.available():
        try:
            text = llm.complete_text(
                "You write concise, honest cover letters for journal submissions. You never overclaim.",
                [{"role": "user", "content": f"Write a cover letter (under 250 words) from {author} to the editor of {venue_name or 'the journal'} submitting “{project.title}”.\n"
                  f"Abstract: {abstract[:1500] or project.topic}\nAuthor notes: {notes or 'none'}\nState what the paper contributes, why it fits the venue, that it is not under review elsewhere "
                  "(as a placeholder the author must confirm), and thank the editor. End with the author's name."}], max_tokens=700)
            return text.strip(), "ai"
        except llm.LLMUnavailable as exc:
            log.info("cover letter fallback: %s", exc)
    lead = nlp.top_sentences(abstract, 2) if abstract else []
    body = (
        f"Dear Editor{'s of ' + venue_name if venue_name else ''},\n\n"
        f"Please consider our manuscript, “{project.title}”, for publication{' in ' + venue_name if venue_name else ''}.\n\n"
        f"{' '.join(lead) if lead else 'The paper examines ' + project.topic.rstrip('.').lower() + '.'}\n\n"
        f"The work contributes to {', '.join(k.lower() for k in keywords[:3]) or 'this area'} and we believe it will interest your readers"
        f"{'. ' + notes.strip() if notes.strip() else '.'}\n\n"
        "We confirm that the manuscript is original, has not been published before and is not under consideration elsewhere. "
        "All authors have approved the submission. [Author to confirm these statements before sending.]\n\n"
        f"Thank you for your time and consideration.\n\nSincerely,\n{author}"
    )
    return body, "local"


def disclosure(project, author: str, uses: list[str], integrity: dict | None) -> str:
    labels = {
        "drafting": "generate first drafts of some passages from the author's notes and cited sources",
        "language": "improve language, clarity and style",
        "search": "search for and summarise literature",
        "analysis": "extract key ideas, methods and technologies from sources",
        "citations": "format citations and the reference list",
    }
    chosen = [labels[u] for u in uses if u in labels] or [labels["language"]]
    parts = ["Statement on the use of AI-assisted tools. During the preparation of this work the author(s) used ReadVibe Research Studio to "
             + (chosen[0] if len(chosen) == 1 else "; ".join(chosen[:-1]) + "; and to " + chosen[-1]) + ". "
             "After using the tool, the author(s) reviewed and edited the content as needed and take full responsibility for the content of the publication."]
    if integrity:
        parts.append(f"Text similarity was screened with the same tool ({integrity['similarity']}% similarity against {integrity['sources_checked']} sources on {integrity['checked_at'][:10]}); "
                     "this screening does not replace the venue's own plagiarism check.")
    return " ".join(parts)
