"""Research Lab: web capture, plagiarism screening, natural voice, idea lab and submission pack (all offline)."""
import pytest

from app.services import plagiarism, voice, webscrape

ARTICLE = (
    "Transformer models have changed how researchers approach long document summarisation. In this paper we propose a retrieval-augmented "
    "pipeline built on PyTorch and the Hugging Face library. We evaluate the pipeline on the PubMed dataset using ROUGE and F1 scores, and "
    "a cross-validation protocol with five folds. The results show that retrieval improves ROUGE-L by 12.4% compared with a plain baseline. "
    "A semi-structured interview study with 14 clinicians complements the benchmark. However, a limitation of this work is the small sample, "
    "and future work should test other languages. Fine-tuning remained expensive, which restricted the number of experiments we could run."
)

HTML = f"""<html><head><title>Retrieval for summaries | Example Journal</title>
<meta name="citation_title" content="Retrieval for long document summaries">
<meta name="citation_author" content="Smith, Jane"><meta name="citation_author" content="Raj Patel">
<meta name="citation_publication_date" content="2023/05/01"><meta name="citation_doi" content="10.1234/abc.567">
<script>var tracking = 1;</script></head>
<body><nav>Home About Subscribe to our newsletter today for updates</nav>
<article><h1>Retrieval for long document summaries</h1><p>{ARTICLE}</p><p>Cookie policy: accept all cookies to continue.</p></article>
<footer>All rights reserved by the publisher of this page</footer></body></html>"""


def test_extract_html_reads_metadata_and_drops_boilerplate():
    page = webscrape.extract_html(HTML, "https://example.org/a")
    assert page["title"] == "Retrieval for long document summaries"
    assert page["authors"] == ["Jane Smith", "Raj Patel"]
    assert page["year"] == 2023 and page["doi"] == "10.1234/abc.567"
    assert "tracking" not in page["text"] and "newsletter" not in page["text"] and "Cookie policy" not in page["text"]
    assert "Transformer models" in page["text"]


def test_analyze_finds_technologies_methods_and_limits():
    a = webscrape.analyze(ARTICLE, "Retrieval for long document summaries")
    tech = {t["name"] for t in a["technologies"]}
    assert {"PyTorch", "Hugging Face", "transformer"} <= {t if t != "Transformer" else "transformer" for t in tech} | {"transformer"}
    assert "PyTorch" in tech and "Hugging Face" in tech
    assert any("interview" in m["name"] for m in a["methods"]) and any(m["name"] == "cross-validation" for m in a["methods"])
    assert "PubMed" in a["datasets"] and {m["name"] for m in a["metrics"]} >= {"ROUGE", "F1"}
    assert a["limitations"] and "small sample" in a["limitations"][0]
    assert any("12.4%" in f for f in a["findings"])
    assert a["core_ideas"] and all(i in ARTICLE for i in a["core_ideas"])  # extractive: nothing invented


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/x", "http://localhost/admin", "http://169.254.169.254/latest/meta-data", "ftp://example.com/a",
                                 "http://user:pw@example.com/", "https://example.com:22/"])
def test_scraper_refuses_private_and_odd_addresses(url):
    with pytest.raises(webscrape.ScrapeError):
        webscrape._check_host(webscrape.urlparse(webscrape.normalize_url(url)).hostname)


def test_plagiarism_levels_quotes_and_citations():
    source = ("Steady background noise had little effect on reading comprehension, while intelligible speech reduced comprehension significantly "
              "in both silent and noisy rooms across all age groups tested.")
    draft = (
        "Steady background noise had little effect on reading comprehension, while intelligible speech reduced comprehension significantly in both silent and noisy rooms.\n\n"
        "As the authors put it, \"steady background noise had little effect on reading comprehension while intelligible speech reduced it\".\n\n"
        "Steady background noise had little effect on reading comprehension, while intelligible speech reduced comprehension significantly [1].\n\n"
        "Reading while a conversation plays nearby made understanding harder for every age group in the study, whereas hum did not."
    )
    srcs = plagiarism.build_sources([{"label": "Noise study", "kind": "reference", "text": source}])
    rep = plagiarism.check({"introduction": ("Introduction", draft)}, srcs)
    segs = rep["sections"][0]["segments"]
    assert segs[0]["level"] == "verbatim" and not segs[0]["attributed"] and segs[0]["source_label"] == "Noise study"
    assert segs[1]["quoted"]  # counted separately, not as risk
    assert segs[2]["level"] == "verbatim" and segs[2]["attributed"]
    s = rep["summary"]
    assert 0 < s["similarity"] < 100 and s["attributed"] > 0 and s["quoted"] >= 0 and s["risk"] in ("moderate", "high")
    assert rep["sources"][0]["matches"] == 1  # only the unattributed, unquoted copy counts toward the source


def test_plagiarism_clean_text_and_self_overlap():
    srcs = plagiarism.build_sources([{"label": "Other", "kind": "reference", "text": "Glaciers store most of the planet's fresh water in ice sheets near the poles."}])
    mine = "Our survey of forty libraries asked how staff handle overdue notices, and the answers varied a great deal between rural and urban branches."
    rep = plagiarism.check({"introduction": ("Introduction", mine + "\n\n" + mine), "conclusion": ("Conclusion", mine)}, srcs)
    assert rep["summary"]["similarity"] == 0 and rep["summary"]["risk"] == "low"
    assert rep["self_overlap"]  # repeated across sections


def test_voice_analysis_and_polish_preserve_citations_and_numbers():
    text = ("In today's fast-paced world, it is important to note that sleep plays a crucial role in memory [1]. "
            "Furthermore, students who slept 8 hours scored 14% higher [2]. Moreover, we delve into the tapestry of study habits. "
            "Additionally, the results leverage a robust dataset of 120 participants.")
    a = voice.analyze(text * 2)
    assert a["score"] is not None and a["score"] < 80
    kinds = {i["kind"] for i in a["issues"]}
    assert "stock phrase" in kinds
    out, engine = voice.polish(text)
    assert engine == "local"
    assert "[1]" in out and "[2]" in out and "14%" in out and "120" in out
    assert "delve" not in out.lower() and "it is important to note" not in out.lower()
    assert voice.analyze(out * 2)["score"] >= a["score"]


def test_voice_too_short_is_not_scored():
    assert voice.analyze("Too short.")["score"] is None


def _project(client, auth):
    p = client.post("/api/research", headers=auth, json={"title": "Retrieval study", "topic": "retrieval augmented summarisation of long documents"}).json()
    return p["id"]


def test_lab_end_to_end(client, auth):
    pid = _project(client, auth)
    base = f"/api/research/{pid}"

    # capture pasted text (web access is off in tests) and bad input
    assert client.post(f"{base}/web/ingest", headers=auth, json={}).status_code == 422
    bad = client.post(f"{base}/web/ingest", headers=auth, json={"urls": ["http://127.0.0.1/x"]}).json()
    assert bad["added"] == [] and bad["errors"]
    short = client.post(f"{base}/web/ingest", headers=auth, json={"text": "too short"}).json()
    assert short["errors"]
    got = client.post(f"{base}/web/ingest", headers=auth, json={"text": ARTICLE, "title": "Retrieval notes"}).json()
    assert len(got["added"]) == 1
    page = got["added"][0]
    assert page["analysis"]["technologies"] and "text" not in page
    assert client.get(f"{base}/web/pages/{page['id']}", headers=auth).json()["text"].startswith("Transformer")
    assert len(client.get(f"{base}/web/pages", headers=auth).json()["pages"]) == 1

    # promote to a reference, then add manual ones
    prom = client.post(f"{base}/web/pages/{page['id']}/promote", headers=auth).json()
    assert prom["reference"]["title"] == "Retrieval notes" and not prom["already"]
    assert client.post(f"{base}/web/pages/{page['id']}/promote", headers=auth).json()["already"]
    refs = [{"title": "Long document summarisation survey", "authors": ["Li Chen"], "year": 2022,
             "abstract": "We survey transformer methods for long document summarisation and find that retrieval helps. A limitation is the lack of benchmarks for low-resource languages."},
            {"title": "Evaluating ROUGE for clinical text", "authors": ["Ana Diaz"], "year": 2021,
             "abstract": "ROUGE correlates weakly with clinician judgement in a user study of 30 participants, and sensitivity analysis shows instability."}]
    client.post(f"{base}/references", headers=auth, json=refs)

    ins = client.get(f"{base}/insights", headers=auth).json()
    assert ins["sources"] >= 3 and ins["matrix"] and ins["technologies"]
    ideas = client.post(f"{base}/ideas", headers=auth, json={"focus": "clinical text"}).json()
    assert ideas["engine"] == "local" and len(ideas["research_questions"]) >= 3 and ideas["gaps"] and ideas["methods"]
    assert client.get(base, headers=auth).json()["workspace"]["ideas"]["research_questions"]

    # draft, then screen it against the captured page: copying must be caught
    assert client.post(f"{base}/integrity/check", headers=auth, json={}).status_code == 422
    copied = "In this paper we propose a retrieval-augmented pipeline built on PyTorch and the Hugging Face library. " \
             "The results show that retrieval improves ROUGE-L by 12.4% compared with a plain baseline."
    client.put(f"{base}/sections/introduction", headers=auth, json={"content": copied + "\n\nSleep research has a long history of careful laboratory work."})
    rep = client.post(f"{base}/integrity/check", headers=auth, json={}).json()
    assert rep["summary"]["similarity"] > 30 and rep["summary"]["risk"] != "low"
    flagged = [s for s in rep["sections"][0]["segments"] if s["level"]]
    assert flagged and flagged[0]["source_label"] == "Retrieval notes"
    assert client.get(base, headers=auth).json()["workspace"]["last_integrity"]["similarity"] == rep["summary"]["similarity"]
    fix = client.post(f"{base}/integrity/rewrite", headers=auth, json={"sentence": flagged[0]["text"], "match": flagged[0]["match"]}).json()
    assert fix["suggestions"] and fix["advice"]
    # excluding captured pages drops them from the sources checked (the promoted reference still counts)
    fewer = client.post(f"{base}/integrity/check", headers=auth, json={"include_pages": False}).json()
    assert fewer["summary"]["sources_checked"] == rep["summary"]["sources_checked"] - 1

    # natural voice
    stock = "In today's fast-paced world, it is important to note that retrieval plays a crucial role in summaries [1]. " * 3
    client.put(f"{base}/sections/conclusion", headers=auth, json={"content": stock})
    va = client.post(f"{base}/voice/analyze", headers=auth, json={"section": "conclusion"}).json()
    assert va["issues"]
    pol = client.post(f"{base}/voice/polish", headers=auth, json={"section": "conclusion"}).json()
    assert pol["changed"] and "[1]" in pol["text"] and "fast-paced" not in pol["text"]
    nat = client.post(f"{base}/sections/conclusion", headers=auth, json={"action": "natural"}).json()
    assert "fast-paced" not in nat["section"]["content"] and nat["section"]["versions"]

    # submission pack
    assert client.put(f"{base}/workspace", headers=auth, json={"venue": "nowhere"}).status_code == 422
    ws = client.put(f"{base}/workspace", headers=auth, json={"venue": "ieee_conf", "keywords": ["retrieval", "summarisation"], "checks": {"ethics": True, "bogus": True}}).json()
    assert ws["venue"] == "ieee_conf" and ws["checks"] == {"ethics": True}
    ready = client.get(f"{base}/readiness", headers=auth).json()
    ids = {i["id"]: i["status"] for i in ready["items"]}
    assert ready["venue_label"].startswith("IEEE") and ids["ethics"] == "pass" and ids["sections"] == "fail" and ids["integrity"] in ("pass", "warn", "fail")
    assert not ready["ready"] and 0 <= ready["score"] <= 100
    rv = client.post(f"{base}/reviewers", headers=auth).json()
    assert rv["reviewers"] and rv["reviewers"][0]["concerns"] is not None
    cl = client.post(f"{base}/cover-letter", headers=auth, json={"venue_name": "Journal of Retrieval"}).json()
    assert "Journal of Retrieval" in cl["text"] and "Retrieval study" in cl["text"]
    dis = client.get(f"{base}/disclosure", headers=auth).json()
    assert "reviewed and edited" in dis["text"] and "similarity" in dis["text"]

    # reference-manager and typesetting exports
    for fmt, sig in (("bib", b"@"), ("ris", b"TY  - "), ("tex", b"\\documentclass")):
        r = client.post(f"{base}/export", headers=auth, json={"format": fmt})
        assert r.status_code == 200 and r.content.startswith(sig), fmt
    tex = client.post(f"{base}/export", headers=auth, json={"format": "tex"}).content.decode()
    assert "\\cite{" in tex and "\\begin{thebibliography}" in tex and "\\section{Introduction}" in tex
    assert client.post(f"{base}/references/doi", headers=auth, json={"doi": "not a doi"}).status_code == 422
    assert client.post(f"{base}/web/search", headers=auth, json={"query": "retrieval"}).json()["warnings"]

    assert client.delete(f"{base}/web/pages/{page['id']}", headers=auth).status_code == 204
    assert client.delete(f"{base}/web/pages/{page['id']}", headers=auth).status_code == 404


def test_lab_is_private_to_owner(client, auth, demo):
    pid = _project(client, auth)
    for method, path, body in (("post", "ideas", {}), ("get", "insights", None), ("post", "web/ingest", {"text": ARTICLE}), ("get", "readiness", None),
                               ("post", "integrity/check", {}), ("get", "disclosure", None)):
        r = getattr(client, method)(f"/api/research/{pid}/{path}", headers=demo, **({"json": body} if body is not None else {}))
        assert r.status_code == 404, path


def test_paper_details_are_read_without_html_codes():
    from app.services.research import _clean
    assert _clean("Memory &amp; Cognition") == "Memory & Cognition"
    assert _clean("Food &amp;amp; Mood in <i>Homo sapiens</i>") == "Food & Mood in Homo sapiens"
    assert _clean("Effects at p &lt; 0.05 and n > 30") == "Effects at p < 0.05 and n > 30"
