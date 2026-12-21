"""Reference-manager and typesetting output for Research Studio: DOI import, BibTeX, RIS and a LaTeX manuscript."""
from __future__ import annotations

import re

import httpx

from ..config import get_settings
from ..models import Reference, ResearchProject
from . import nlp

_CITE_TEX = re.compile(r"\[(\d+(?:\s*[,–\-]\s*\d+)*)\]")
_VENUE_CONF = re.compile(r"conference|proceedings|symposium|workshop", re.I)


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    return " ".join(re.sub(r"<[^>]+>", " ", text).split()) or None


def fetch_doi(doi: str) -> dict:
    """One Crossref record as a reference dict. Raises ValueError with a readable reason."""
    settings = get_settings()
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi.strip(), flags=re.I)
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        raise ValueError("That is not a valid DOI (it looks like 10.1000/abc123)")
    if not settings.research_online:
        raise ValueError("Online look-up is turned off on this server")
    try:
        r = httpx.get(f"https://api.crossref.org/works/{doi}", params={"mailto": settings.contact_email}, timeout=settings.research_timeout_seconds)
    except httpx.HTTPError:
        raise ValueError("Crossref did not answer. Try again in a moment")
    if r.status_code == 404:
        raise ValueError("No record was found for that DOI")
    if r.status_code >= 400:
        raise ValueError("Crossref could not look that up right now")
    it = r.json()["message"]
    authors = [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "") for a in it.get("author", [])][:12]
    issued = (it.get("issued", {}).get("date-parts") or [[None]])[0][0]
    return {
        "title": " ".join((it.get("title") or ["Untitled"])[0].split()), "authors": [a for a in authors if a], "year": issued,
        "venue": (it.get("container-title") or [None])[0], "doi": doi, "url": it.get("URL"), "abstract": _clean(it.get("abstract")),
        "citations": it.get("is-referenced-by-count") or 0, "provider": "Crossref", "relevance": 0.7,
        "publication_type": (it.get("type") or "article").replace("-", " ").capitalize(), "open_access": bool(it.get("license")),
    }


def _keys(refs: list[Reference]) -> list[str]:
    used: set[str] = set()
    out = []
    for r in refs:
        last = re.sub(r"[^A-Za-z]", "", r.authors[0].split()[-1]) if r.authors else ""
        word = next((w for w in re.findall(r"[A-Za-z]{4,}", r.title) if w.lower() not in nlp.STOPWORDS), "work")
        base = f"{(last or 'anon').lower()}{r.year or ''}{word.lower()}"
        key, n = base, 2
        while key in used:
            key, n = f"{base}{n}", n + 1
        used.add(key)
        out.append(key)
    return out


def _bib(s: str) -> str:
    return s.replace("\\", " ").replace("{", "(").replace("}", ")").replace("&", r"\&").replace("%", r"\%").replace("_", r"\_").replace("#", r"\#")


def export_bibtex(project: ResearchProject) -> bytes:
    refs = [r for r in project.references if r.included]
    out = []
    for key, r in zip(_keys(refs), refs):
        conf = bool(_VENUE_CONF.search((r.venue or "") + " " + (r.publication_type or "")))
        fields = [("author", " and ".join(r.authors)), ("title", "{" + _bib(r.title) + "}"), ("year", str(r.year or "")),
                  ("booktitle" if conf else "journal", _bib(r.venue or "")), ("doi", r.doi or ""), ("url", r.url or "")]
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields if v)
        out.append(f"@{'inproceedings' if conf else 'article'}{{{key},\n{body}\n}}")
    return ("\n\n".join(out) + "\n").encode("utf-8")


def export_ris(project: ResearchProject) -> bytes:
    lines = []
    for r in (x for x in project.references if x.included):
        lines.append("TY  - " + ("CONF" if _VENUE_CONF.search((r.venue or "") + " " + (r.publication_type or "")) else "JOUR"))
        lines += [f"AU  - {a}" for a in r.authors]
        lines.append(f"TI  - {r.title}")
        for tag, val in (("JO", r.venue), ("PY", r.year), ("DO", r.doi), ("UR", r.url), ("AB", r.abstract)):
            if val:
                lines.append(f"{tag}  - {val}")
        lines += ["ER  - ", ""]
    return "\r\n".join(lines).encode("utf-8")


def _tex(s: str) -> str:
    table = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
             "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(table.get(c, c) for c in s)


def export_latex(project: ResearchProject, author: str, format_citation, section_titles: dict[str, str]) -> bytes:
    refs = [r for r in project.references if r.included]
    keys = _keys(refs)

    def cites(m: re.Match) -> str:
        nums: list[int] = []
        for part in re.split(r"\s*,\s*", m.group(1)):
            if re.search(r"[–\-]", part):
                a, b = (int(x) for x in re.split(r"\s*[–\-]\s*", part)[:2])
                nums += list(range(a, min(b, a + 60) + 1))
            else:
                nums.append(int(part))
        ks = [keys[n - 1] for n in nums if 1 <= n <= len(keys)]
        return "\\cite{" + ",".join(ks) + "}" if ks else m.group(0)

    out = [r"\documentclass[11pt]{article}", r"\usepackage[utf8]{inputenc}", r"\usepackage[T1]{fontenc}", r"\usepackage{hyperref}",
           r"\usepackage[margin=1in]{geometry}", "", f"\\title{{{_tex(project.title)}}}", f"\\author{{{_tex(author)}}}", r"\date{\today}", "",
           r"\begin{document}", r"\maketitle", ""]
    sections = project.sections or {}
    for key, title in section_titles.items():
        body = ((sections.get(key) or {}).get("content") or "").strip()
        if not body:
            continue
        if key == "abstract":
            out += [r"\begin{abstract}", _CITE_TEX.sub(cites, _tex(body)), r"\end{abstract}", ""]
        else:
            out += [f"\\section{{{_tex(title)}}}", ""] + [_CITE_TEX.sub(cites, _tex(p)) + "\n" for p in nlp.paragraphs(body)]
    if refs:
        out.append(r"\begin{thebibliography}{99}")
        out += [f"\\bibitem{{{k}}} {_tex(format_citation(r, project.citation_style, i))}" for i, (k, r) in enumerate(zip(keys, refs), 1)]
        out.append(r"\end{thebibliography}")
    out.append(r"\end{document}")
    return "\n".join(out).encode("utf-8")
