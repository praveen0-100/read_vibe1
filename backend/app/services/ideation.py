"""Idea Lab and cross-source insights: from a rough idea to research questions, gaps and a method, grounded in the collected sources.

With a model available the plan is written by it (and told to use only the supplied evidence). Without one, the local engine
builds it from what the sources actually say: recurring concepts, concepts that never appear together, and the limitations
and future-work sentences authors wrote themselves.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from itertools import combinations

from . import llm, nlp, webscrape

log = logging.getLogger("readvibe.ideation")

_SCHEMA = {
    "type": "object",
    "properties": {
        "research_questions": {"type": "array", "items": {"type": "string"}},
        "hypotheses": {"type": "array", "items": {"type": "string"}},
        "gaps": {"type": "array", "items": {"type": "string"}},
        "novelty_angles": {"type": "array", "items": {"type": "string"}},
        "methods": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "why": {"type": "string"}}, "required": ["name", "why"]}},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "contribution": {"type": "string"},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["research_questions", "hypotheses", "gaps", "novelty_angles", "methods", "keywords", "contribution", "risks"],
}


def source_records(project, pages: list[dict]) -> list[dict]:
    """Every included reference and captured page as {title, year, text, analysis}."""
    recs = []
    promoted = {pg.get("reference_id") for pg in pages} - {None}  # a promoted page is already listed by its full text
    for r in project.references:
        if not r.included or r.id in promoted:
            continue
        text = " ".join(x for x in (r.abstract, r.summary) if x)
        if len(text.split()) >= 12:
            recs.append({"id": r.id, "kind": "reference", "title": r.title, "year": r.year, "authors": r.authors or [],
                         "text": text, "analysis": webscrape.analyze(text, r.title)})
    for p in pages:
        recs.append({"id": p["id"], "kind": "web", "title": p["title"], "year": p.get("year"), "authors": p.get("authors") or [],
                     "text": p.get("text", ""), "analysis": p.get("analysis") or webscrape.analyze(p.get("text", ""), p["title"])})
    return recs


def insights(recs: list[dict]) -> dict:
    """Literature matrix, technology landscape, recurring ideas and conflicting limitations across the sources."""
    matrix, tech, methods, datasets, metrics = [], {}, {}, {}, {}
    for r in recs:
        a = r["analysis"]
        matrix.append({
            "id": r["id"], "kind": r["kind"], "title": r["title"], "year": r["year"],
            "authors": (r["authors"] or [])[:3],
            "contribution": (a["contributions"] or a["core_ideas"] or [""])[0],
            "methods": [m["name"] for m in a["methods"][:4]],
            "technologies": [t["name"] for t in a["technologies"][:5]],
            "datasets": a["datasets"][:3],
            "metrics": [m["name"] for m in a["metrics"][:4]],
            "finding": (a["findings"] or [""])[0],
            "limitation": (a["limitations"] or [""])[0],
        })
        for bucket, items in ((tech, a["technologies"]), (methods, a["methods"]), (metrics, a["metrics"])):
            for it in items:
                e = bucket.setdefault(it["name"], {"name": it["name"], "category": it.get("category"), "sources": [], "mentions": 0})
                e["sources"].append(r["title"])
                e["mentions"] += it["count"]
        for d in a["datasets"]:
            e = datasets.setdefault(d, {"name": d, "category": "Dataset", "sources": [], "mentions": 1})
            e["sources"].append(r["title"])
    rank = lambda b: sorted(b.values(), key=lambda e: (-len(set(e["sources"])), -e["mentions"]))[:15]
    phrase_sources: dict[str, set[str]] = {}
    for r in recs:
        for ph in r["analysis"]["key_phrases"]:
            phrase_sources.setdefault(ph.lower(), set()).add(r["title"])
    recurring = sorted(((p, len(s)) for p, s in phrase_sources.items() if len(s) >= 2), key=lambda x: -x[1])[:12]
    years = [r["year"] for r in recs if r["year"]]
    return {
        "sources": len(recs),
        "matrix": matrix,
        "technologies": rank(tech),
        "methods": rank(methods),
        "datasets": rank(datasets),
        "metrics": rank(metrics),
        "recurring_ideas": [{"idea": p, "sources": n} for p, n in recurring],
        "limitations": [{"source": r["title"], "text": l} for r in recs for l in r["analysis"]["limitations"][:2]][:14],
        "year_range": [min(years), max(years)] if years else None,
    }


def unexplored_pairs(recs: list[dict], top: int = 4) -> list[tuple[str, str]]:
    """Frequent concepts that no single source discusses together: a cheap, evidence-based signal for a gap."""
    per_source = [{p.lower() for p in r["analysis"]["key_phrases"]} for r in recs]
    freq = Counter(p for s in per_source for p in s)
    common = [p for p, n in freq.most_common(14) if n >= 2 and len(p) > 3]
    pairs = []
    for a, b in combinations(common, 2):
        if a in b or b in a or set(a.split()) & set(b.split()):
            continue
        if not any(a in s and b in s for s in per_source):
            pairs.append((a, b, freq[a] + freq[b]))
    pairs.sort(key=lambda x: -x[2])
    return [(a, b) for a, b, _ in pairs[:top]]


def _local(project, recs: list[dict], ins: dict) -> dict:
    topic = project.topic.rstrip(".").strip()
    corpus = " ".join(r["title"] + ". " + r["text"][:1500] for r in recs)
    concepts = [c for c in nlp.key_phrases(topic + ". " + corpus, 10) if len(c) > 3]
    c = [x.lower() for x in concepts] + ["the main factor", "the outcome", "the context", "the population"]
    pairs = unexplored_pairs(recs)
    gaps = [f"“{a}” and “{b}” each recur across the sources, but none of them studies the two together." for a, b in pairs]
    gaps += [l["text"] for l in ins["limitations"][:3]]
    if ins["year_range"] and ins["year_range"][1] < 2022:
        gaps.append(f"The newest collected source is from {ins['year_range'][1]}; recent work on {c[0]} may be missing.")
    if not recs:
        gaps.append("No sources are collected yet. Discover papers or capture web pages so gaps can be drawn from evidence.")
    rqs = [
        f"How does {c[0]} relate to {c[1]} in the context of {topic.lower()}?",
        f"Which factors moderate the effect of {c[0]} on {c[2]}?",
        f"What do existing studies of {c[1]} leave unexplained, and how could {c[3]} address it?",
        f"How can {c[0]} be measured reliably, and does the measure hold across settings?",
    ]
    hyps = [f"H1: Higher {c[0]} is associated with better outcomes in {c[1]}.",
            f"H2: The relationship between {c[0]} and {c[2]} is stronger when {c[3]} is present.",
            f"H0: There is no measurable relationship between {c[0]} and {c[1]}."]
    methods = []
    if ins["methods"]:
        methods.append({"name": ins["methods"][0]["name"].capitalize(), "why": f"Used by {len(set(ins['methods'][0]['sources']))} collected source(s), so results stay comparable."})
    methods += [
        {"name": "Systematic literature review", "why": "Maps the evidence before committing to a new study; fits an early-stage idea."},
        {"name": "Survey or questionnaire", "why": "Fast way to test hypotheses about attitudes or behaviour with a defined sample."},
        {"name": "Controlled experiment or user study", "why": "Best for cause and effect when the factor can be manipulated."},
    ]
    return {
        "research_questions": rqs, "hypotheses": hyps, "gaps": gaps[:7],
        "novelty_angles": [f"Combine {a} with {b}" for a, b in pairs[:3]] or [f"Apply {c[0]} to a setting the collected sources do not cover"],
        "methods": methods[:4], "keywords": [x.title() for x in concepts[:8]],
        "contribution": f"This work examines {topic.lower()} by relating {c[0]} to {c[1]}, and clarifies where current evidence is thin.",
        "risks": ["Scope may be too broad: narrow to one population or setting.", "Sources are mostly abstracts; read the full papers before relying on a claim.",
                  "Check that a similar study has not been published in the last two years."],
    }


def ideate(project, pages: list[dict], focus: str = "") -> dict:
    recs = source_records(project, pages)
    ins = insights(recs)
    local = _local(project, recs, ins)
    if llm.available():
        evidence = "\n".join(f"- {r['title']} ({r['year'] or 'n.d.'}): {r['text'][:420]}" for r in recs[:14]) or "No sources collected yet."
        try:
            data = llm.complete_json(
                llm.RESEARCH_SYSTEM,
                f"Research idea: {project.topic}\n" + (f"Researcher's focus: {focus}\n" if focus else "")
                + f"Evidence collected so far:\n{evidence}\n\n"
                "Propose: 4 sharp research questions; 3 testable hypotheses (include a null); 3-6 gaps that the evidence above actually shows "
                "(name the source when you can); 3 novelty angles; 3 suitable methods with one-line reasons; 6-8 keywords; a two-sentence "
                "contribution statement; 3 risks. Do not invent studies or statistics.",
                _SCHEMA, max_tokens=3500,
            )
            for k in _SCHEMA["required"]:
                if not data.get(k):
                    data[k] = local[k]
            return {**data, "engine": "ai", "evidence_used": len(recs), "insights": ins}
        except llm.LLMUnavailable as exc:
            log.info("ideation fallback: %s", exc)
    return {**local, "engine": "local", "evidence_used": len(recs), "insights": ins}
