"""Similarity and plagiarism screening for Research Studio.

How it works (all local, no key needed):

* Every draft sentence is compared with every source sentence in three ways: shared 4-word runs (verbatim copying),
  the longest unbroken run of copied words, and stemmed content-word overlap (a close paraphrase keeps the same ideas).
* Quoted text and sentences that carry a citation are reported separately: they are shown but not counted as risk, because
  properly attributed overlap is normal scholarship.
* Sections are also compared with each other (self-overlap).
* Optionally the strongest unflagged sentences are searched in OpenAlex and Wikipedia, and what comes back is added as sources.

The score is a screening aid. It cannot see paywalled papers or the whole web, and it does not decide whether something is
plagiarism: a person has to read the highlighted passages against their sources.
"""
from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx

from ..config import get_settings
from . import nlp

N = 4  # words per shingle
MIN_WORDS = 6  # shorter sentences are never scored
MAX_SOURCE_WORDS = 900_000

_CITE = re.compile(r"\[\d+(?:\s*[,–\-]\s*\d+)*\]|\((?:[A-Z][A-Za-z\-']+(?: et al\.?)?(?: (?:&|and) [A-Z][A-Za-z\-']+)?),? (?:19|20)\d\d[a-z]?(?:[,;][^)]*)?\)|\bet al\.")
_QUOTE = re.compile(r"[\"“”]([^\"“”]{20,})[\"“”]")
_SPLIT = nlp._SENT_SPLIT_RE
_ABBREV = nlp._ABBREV


def split_sentences(text: str) -> list[list[str]]:
    """Paragraphs of sentences, keeping short ones (unlike nlp.sentences) so the draft can be shown whole."""
    out = []
    for para in nlp.paragraphs(text):
        para = " ".join(para.split())
        sents, buf = [], ""
        for part in _SPLIT.split(para):
            buf = f"{buf} {part}".strip() if buf else part
            if _ABBREV.search(buf):
                continue
            sents.append(buf)
            buf = ""
        if buf:
            sents.append(buf)
        out.append(sents)
    return out


def _grams(tokens: list[str]) -> list[int]:
    return [hash(tuple(tokens[i : i + N])) for i in range(len(tokens) - N + 1)]


def _stems(text: str) -> set[str]:
    return {nlp.stem(w) for w in nlp.content_words(text)}


class Source:
    def __init__(self, label: str, kind: str, text: str, url: str | None = None, ref: str | None = None) -> None:
        self.label, self.kind, self.url, self.ref = label, kind, url, ref
        self.sents = [s for para in split_sentences(text) for s in para]
        self.words = len(nlp.words(text))
        self.sh: dict[int, int] = {}
        self.stems: list[set[str]] = []
        self.inv: dict[str, list[int]] = defaultdict(list)
        for i, s in enumerate(self.sents):
            for g in _grams(nlp.words(s)):
                self.sh.setdefault(g, i)
            st = _stems(s)
            self.stems.append(st)
            for w in st:
                self.inv[w].append(i)


def build_sources(items: list[dict]) -> list[Source]:
    """items: {label, kind, text, url?, ref?}. A word budget keeps a large library from exhausting memory."""
    out, budget = [], MAX_SOURCE_WORDS
    for it in items:
        text = (it.get("text") or "").strip()
        if len(text.split()) < 8:
            continue
        if budget <= 0:
            break
        src = Source(it["label"], it["kind"], text, it.get("url"), it.get("ref"))
        budget -= src.words
        out.append(src)
    return out


def _match(tokens: list[str], text: str, sources: list[Source]) -> dict | None:
    grams = _grams(tokens)
    stems = _stems(text)
    best: dict | None = None
    for si, src in enumerate(sources):
        hits = [src.sh.get(g) for g in grams]
        n_hit = sum(1 for h in hits if h is not None)
        containment = n_hit / len(grams) if grams else 0.0
        run = longest = 0
        for h in hits:
            run = run + 1 if h is not None else 0
            longest = max(longest, run)
        run_words = longest + N - 1 if longest else 0
        match_sentence = None
        if n_hit:
            votes: dict[int, int] = defaultdict(int)
            for h in hits:
                if h is not None:
                    votes[h] += 1
            match_sentence = max(votes, key=votes.get)
        # paraphrase: shared stemmed content words with one source sentence
        dice = 0.0
        if len(stems) >= 5:
            cands: dict[int, int] = defaultdict(int)
            for w in stems:
                for i in src.inv.get(w, ()):
                    cands[i] += 1
            for i, shared in cands.items():
                if shared < 4:
                    continue
                d = 2 * shared / (len(stems) + len(src.stems[i]))
                if d > dice:
                    dice = d
                    if match_sentence is None or containment < 0.2:
                        match_sentence = i
        level = None
        if containment >= 0.55 or run_words >= 12:
            level = "verbatim"
        elif (containment >= 0.3 and run_words >= 6) or run_words >= 9:
            level = "near"
        elif dice >= 0.62:
            level = "paraphrase"
        if not level:
            continue
        rank = {"verbatim": 3, "near": 2, "paraphrase": 1}[level]
        score = max(containment, dice * 0.9)
        cand = {"source": si, "level": level, "overlap": round(score, 2), "run": run_words,
                "match": src.sents[match_sentence] if match_sentence is not None else None, "_rank": (rank, score)}
        if best is None or cand["_rank"] > best["_rank"]:
            best = cand
    if best:
        best.pop("_rank")
    return best


def _is_quoted(s: str) -> bool:
    quoted = sum(len(m.group(1)) for m in _QUOTE.finditer(s))
    return quoted >= 0.6 * len(s)


def check(sections: dict[str, tuple[str, str]], sources: list[Source], *, self_check: bool = True) -> dict:
    """sections: key -> (title, text). Returns the full report (see module docstring)."""
    self_sources: dict[str, Source] = {}
    if self_check:
        for key, (title, text) in sections.items():
            if len(text.split()) >= 20:
                self_sources[key] = Source(f"Your {title}", "self", text)

    out_sections, self_overlap = [], []
    totals = defaultdict(int)
    src_words: dict[int, int] = defaultdict(int)
    src_hits: dict[int, int] = defaultdict(int)
    total_words = 0
    for key, (title, text) in sections.items():
        segments, sec_words, sec_flag = [], 0, 0
        others = [s for k, s in self_sources.items() if k != key]
        for pi, para in enumerate(split_sentences(text)):
            for s in para:
                toks = nlp.words(s)
                w = len(toks)
                sec_words += w
                seg = {"text": s, "p": pi, "level": None, "attributed": bool(_CITE.search(s)), "quoted": _is_quoted(s), "words": w}
                if w >= MIN_WORDS:
                    m = _match(toks, s, sources) if sources else None
                    if m:
                        src = sources[m["source"]]
                        seg.update(level=m["level"], source=m["source"], overlap=m["overlap"], run=m["run"],
                                   match=(m["match"] or "")[:360], source_label=src.label)
                    if others:
                        sm = _match(toks, s, others)
                        if sm and sm["level"] in ("verbatim", "near"):
                            self_overlap.append({"section": key, "title": title, "sentence": s, "also_in": others[sm["source"]].label,
                                                 "level": sm["level"]})
                if seg["level"]:
                    if seg["quoted"]:
                        totals["quoted"] += w
                    elif seg["attributed"]:
                        totals["attributed"] += w
                    else:
                        totals[seg["level"]] += w
                        sec_flag += w
                        src_words[seg["source"]] += w
                        src_hits[seg["source"]] += 1
                segments.append(seg)
        total_words += sec_words
        out_sections.append({"key": key, "title": title, "words": sec_words,
                             "similarity": round(100 * sec_flag / sec_words, 1) if sec_words else 0.0, "segments": segments})

    flagged = totals["verbatim"] + totals["near"] + totals["paraphrase"]
    similarity = round(100 * flagged / total_words, 1) if total_words else 0.0
    risk = "low" if similarity < 8 else "moderate" if similarity < 20 else "high"
    return {
        "summary": {
            "words": total_words,
            "similarity": similarity,
            "originality": round(100 - similarity, 1),
            "attributed": round(100 * totals["attributed"] / total_words, 1) if total_words else 0.0,
            "quoted": round(100 * totals["quoted"] / total_words, 1) if total_words else 0.0,
            "verbatim": totals["verbatim"], "near": totals["near"], "paraphrase": totals["paraphrase"],
            "risk": risk, "sources_checked": len(sources),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        },
        "sections": out_sections,
        "sources": [
            {"index": i, "label": s.label, "kind": s.kind, "url": s.url, "ref": s.ref, "matches": src_hits.get(i, 0),
             "share": round(100 * src_words.get(i, 0) / total_words, 1) if total_words else 0.0}
            for i, s in enumerate(sources)
        ],
        "self_overlap": self_overlap[:20],
        "disclaimer": ("A screening aid, not a verdict. It only compares your text with the sources listed here, plus a scholarly and Wikipedia "
                       "look-up when enabled. It cannot see paywalled papers or the full web, and a low score does not prove originality."),
    }


# ─── Optional online look-up ──────────────────────────────────────────────────
def _distinctive(report: dict, limit: int) -> list[str]:
    """Unflagged, uncited, content-rich sentences: the ones most worth searching for."""
    cands = []
    for sec in report["sections"]:
        for seg in sec["segments"]:
            if seg["level"] or seg["attributed"] or seg["quoted"] or seg["words"] < 12:
                continue
            cw = nlp.content_words(seg["text"])
            cands.append((len(set(cw)) / max(1, seg["words"]) * min(seg["words"], 30), seg["text"]))
    cands.sort(reverse=True)
    return [s for _, s in cands[:limit]]


def _query_words(sentence: str, n: int = 9) -> str:
    cw = sorted(set(nlp.content_words(sentence)), key=lambda w: -len(w))[:n]
    return " ".join(cw)


def _openalex_abs(inv: dict | None) -> str:
    if not inv:
        return ""
    return " ".join(w for _, w in sorted((p, w) for w, ps in inv.items() for p in ps))


def _lookup(sentence: str, client: httpx.Client) -> list[dict]:
    q = _query_words(sentence)
    found = []
    try:
        r = client.get("https://api.openalex.org/works", params={"search": q, "per-page": 3, "mailto": get_settings().contact_email,
                                                                   "select": "title,doi,abstract_inverted_index,id"})
        r.raise_for_status()
        for w in r.json().get("results", []):
            abstract = _openalex_abs(w.get("abstract_inverted_index"))
            if abstract:
                found.append({"label": w.get("title") or "Scholarly work", "kind": "scholarly", "text": abstract, "url": w.get("doi") or w.get("id")})
    except Exception:
        pass
    try:
        r = client.get("https://en.wikipedia.org/w/api.php", params={
            "action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 2, "prop": "extracts", "exintro": 1, "explaintext": 1,
            "exlimit": 2, "format": "json"})
        r.raise_for_status()
        for page in (r.json().get("query", {}).get("pages") or {}).values():
            if page.get("extract"):
                found.append({"label": f"Wikipedia: {page['title']}", "kind": "web",
                              "text": page["extract"], "url": "https://en.wikipedia.org/wiki/" + page["title"].replace(" ", "_")})
    except Exception:
        pass
    return found


def online_sources(report: dict, limit: int = 6) -> tuple[list[dict], dict]:
    settings = get_settings()
    if not settings.research_online:
        return [], {"queried": 0, "found": 0, "note": "Online look-up is turned off on this server."}
    sentences = _distinctive(report, limit)
    if not sentences:
        return [], {"queried": 0, "found": 0, "note": "No sentences needed an online look-up."}
    items: list[dict] = []
    with httpx.Client(timeout=settings.research_timeout_seconds, headers={"User-Agent": "ReadVibeResearch/1.0"}) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for found in pool.map(lambda s: _lookup(s, client), sentences):
                items += found
    seen, unique = set(), []
    for it in items:
        key = it["label"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(it)
    return unique, {"queried": len(sentences), "found": len(unique), "note": None}


# ─── Fix-it help ──────────────────────────────────────────────────────────────
_SWAPS = [
    (r"\bin order to\b", "to"), (r"\bdue to the fact that\b", "because"), (r"\ba (?:large|great) number of\b", "many"),
    (r"\bin the event that\b", "if"), (r"\bhas the ability to\b", "can"), (r"\bprior to\b", "before"), (r"\bsubsequent to\b", "after"),
    (r"\bin spite of the fact that\b", "although"), (r"\bwith regard to\b", "about"), (r"\bfor the purpose of\b", "for"),
]
_CLAUSE = re.compile(r"^(?P<main>[^,;]{20,}?)\s+(?P<conj>because|although|while|since|whereas|when|if)\s+(?P<sub>[^.]{12,})\.$", re.I)


def local_restructure(sentence: str) -> str:
    """A mechanical starting point for rewording: plain-word swaps and clause reordering. The author still has to make it their own."""
    s = sentence
    for pat, rep in _SWAPS:
        s = re.sub(pat, rep, s, flags=re.I)
    m = _CLAUSE.match(s.strip())
    cites = "".join(_CITE.findall(s))
    if m and not _CITE.search(m.group("main")):
        sub = m.group("sub").rstrip()
        main = m.group("main")
        conj = m.group("conj").capitalize()
        s = f"{conj} {sub.rstrip('.')}, {main[0].lower() + main[1:]}."
        if cites and cites not in s:
            s = s.rstrip(".") + f" {cites}."
    return s
