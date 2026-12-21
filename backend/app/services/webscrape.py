"""Web capture for Research Studio: fetch a page, strip it to its article text and pull out the research content.

Three layers, each usable alone:

* `fetch` / `capture`: a guarded HTTP fetch (public hosts only, redirects re-checked, size capped) and a readable-text
  extractor for HTML and PDF. The extractor keeps citation metadata (`citation_title`, `citation_author`, DOI, date).
* `analyze`: extractive analysis of any text: core ideas, contributions, technologies, methods, datasets, metrics,
  findings and limitations. Every item is a sentence or term that is really in the text, so nothing is invented.
* `search_web`: best-effort discovery (arXiv plus DuckDuckGo) so a scholar can start from a topic and not only a URL.
"""
from __future__ import annotations

import ipaddress
import io
import re
import socket
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx

from ..config import get_settings
from . import nlp

MAX_BYTES = 6 * 1024 * 1024
MAX_REDIRECTS = 4
MAX_TEXT_CHARS = 60_000
USER_AGENT = "ReadVibeResearchReader/1.0 (academic reading tool)"
ALLOWED_PORTS = {None, 80, 443, 8080, 8443}


class ScrapeError(Exception):
    """A readable reason a page could not be captured (shown to the user as is)."""


# ─── Safe fetching ────────────────────────────────────────────────────────────
def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise ScrapeError("Enter a web address")
    if not re.match(r"^[a-z][a-z0-9+.\-]*://", url, re.I):
        url = "https://" + url
    parts = urlparse(url)
    if parts.scheme not in ("http", "https"):
        raise ScrapeError("Only http and https addresses can be captured")
    if not parts.hostname:
        raise ScrapeError("That doesn't look like a web address")
    if parts.username or parts.password:
        raise ScrapeError("Addresses with a login in them are not supported")
    if parts.port not in ALLOWED_PORTS:
        raise ScrapeError("That port is not allowed")
    return parts._replace(fragment="").geturl()


def _check_host(host: str) -> None:
    """Refuse hosts that resolve to private, loopback or link-local addresses (the server must not become a proxy into its network)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise ScrapeError("Could not find that site")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ScrapeError("That address points to a private network and can't be captured")


def fetch(url: str) -> tuple[str, str, bytes, str | None]:
    """Returns (final_url, content_type, body, declared_charset)."""
    settings = get_settings()
    if not settings.research_online:
        raise ScrapeError("Web access is turned off on this server")
    current = normalize_url(url)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/pdf,text/plain;q=0.8,*/*;q=0.5"}
    try:
        with httpx.Client(timeout=settings.research_timeout_seconds + 6, follow_redirects=False, headers=headers) as client:
            for _ in range(MAX_REDIRECTS + 1):
                _check_host(urlparse(current).hostname or "")
                with client.stream("GET", current) as r:
                    location = r.headers.get("location")
                    if r.status_code in (301, 302, 303, 307, 308) and location:
                        current = normalize_url(urljoin(current, location))
                        continue
                    if r.status_code >= 400:
                        raise ScrapeError(f"The site answered with an error ({r.status_code})")
                    ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                    charset = None
                    m = re.search(r"charset=([\w\-]+)", r.headers.get("content-type", ""), re.I)
                    if m:
                        charset = m.group(1)
                    body = bytearray()
                    for chunk in r.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            break
                    return current, ctype, bytes(body[:MAX_BYTES]), charset
            raise ScrapeError("The page redirected too many times")
    except httpx.TimeoutException:
        raise ScrapeError("The site took too long to answer")
    except httpx.HTTPError:
        raise ScrapeError("Could not reach that site")


# ─── HTML extraction ──────────────────────────────────────────────────────────
_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "iframe", "button", "template", "select", "head"}
_FLUSH = {"p", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "article", "tr", "br", "pre", "figcaption", "dd", "dt", "table", "ul", "ol", "main"}
_BOILER = re.compile(
    r"\b(cookie|subscribe to|sign (?:in|up)|log ?in|all rights reserved|privacy policy|terms of (?:use|service)|share this|follow us|"
    r"advertisement|skip to (?:main )?content|accept all|newsletter|view a pdf|submitted on|cite as|bibliographic|download (?:the )?pdf|export (?:bibtex )?citation)\b", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>)\]]+[^\s\"'<>)\].,;])", re.I)


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, list[str]] = {}
        self.blocks: list[tuple[str, str]] = []
        self.title = ""
        self._skip = 0
        self._buf: list[str] = []
        self._kind = "p"
        self._in_title = False
        self._head = False

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split())
        self._buf = []
        if text:
            self.blocks.append((self._kind, text))
        self._kind = "p"

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            key = (a.get("name") or a.get("property") or a.get("itemprop") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, []).append(a["content"].strip())
        if tag in _SKIP and tag != "head":
            self._skip += 1
            return
        if self._skip:
            return
        if tag in _FLUSH:
            self._flush()
            if tag in ("h1", "h2", "h3", "h4"):
                self._kind = "h"
            elif tag == "li":
                self._kind = "li"
            elif tag == "blockquote":
                self._kind = "q"

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP and tag != "head":
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in _FLUSH:
            self._flush()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self._buf.append(data)

    def close(self):
        super().close()
        self._flush()


def _first(meta: dict[str, list[str]], *keys: str) -> str | None:
    for k in keys:
        if meta.get(k):
            return meta[k][0]
    return None


def _year_of(value: str | None) -> int | None:
    m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", value or "")
    return int(m.group(1)) if m else None


def _clean_authors(raw: list[str]) -> list[str]:
    out: list[str] = []
    for a in raw:
        for part in re.split(r";|\band\b|&", a):
            part = part.strip(" ,")
            if part.count(",") == 1 and len(part.split()) <= 4:  # "Smith, Jane" -> "Jane Smith"
                last, first = (x.strip() for x in part.split(","))
                part = f"{first} {last}".strip()
            if 2 <= len(part) <= 70 and part not in out and not part.lower().startswith("http"):
                out.append(part)
    return out[:12]


def extract_html(html: str, url: str) -> dict:
    parser = _Extractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed markup should never lose the whole page
        pass
    meta = parser.meta
    blocks = parser.blocks

    headings = [t for k, t in blocks if k == "h" and 3 <= len(t) <= 160]
    title = (_first(meta, "citation_title", "dc.title", "og:title", "twitter:title")
             or " ".join(parser.title.split()) or (headings[0] if headings else "") or urlparse(url).netloc)
    title = re.sub(r"\s*[|\-–—]\s*[^|\-–—]{2,40}$", "", title) if len(title) > 60 else title

    seen: set[str] = set()
    paras: list[str] = []
    for kind, text in blocks:
        words = len(text.split())
        if kind == "h":
            if len(text) <= 160:
                paras.append(f"## {text}")
            continue
        if words < 7 or _BOILER.search(text) and words < 25:
            continue
        key = text.lower()[:120]
        if key in seen:
            continue
        seen.add(key)
        paras.append(text)
    # drop headings that lead nowhere (a heading must be followed by body text)
    cleaned: list[str] = []
    for i, p in enumerate(paras):
        if p.startswith("## ") and (i + 1 >= len(paras) or paras[i + 1].startswith("## ")):
            continue
        cleaned.append(p)
    text = "\n\n".join(cleaned)[:MAX_TEXT_CHARS]

    abstract = _first(meta, "citation_abstract", "dc.description", "description", "og:description")
    if not abstract:
        for i, p in enumerate(cleaned[:-1]):
            if re.fullmatch(r"## (?:abstract|summary)", p, re.I):
                abstract = cleaned[i + 1]
                break
    doi = _first(meta, "citation_doi", "dc.identifier", "prism.doi")
    if doi:
        m = DOI_RE.search(doi)
        doi = m.group(1) if m else None
    if not doi:
        m = DOI_RE.search(text[:6000]) or DOI_RE.search(html[:20000])
        doi = m.group(1) if m else None
    authors = _clean_authors(meta.get("citation_author") or meta.get("dc.creator") or meta.get("author") or meta.get("article:author") or [])
    date = _first(meta, "citation_publication_date", "citation_date", "citation_online_date", "article:published_time", "dc.date", "date", "datepublished")
    keywords = [k.strip() for k in re.split(r"[;,]", _first(meta, "citation_keywords", "keywords") or "") if k.strip()][:10]
    return {
        "title": title[:300],
        "authors": authors,
        "year": _year_of(date),
        "venue": _first(meta, "citation_journal_title", "citation_conference_title", "og:site_name"),
        "doi": doi,
        "abstract": " ".join(abstract.split())[:2500] if abstract else None,
        "keywords": keywords,
        "pdf_url": urljoin(url, _first(meta, "citation_pdf_url") or "") if _first(meta, "citation_pdf_url") else None,
        "headings": headings[:30],
        "text": text,
    }


def extract_pdf(data: bytes, url: str) -> dict:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for page in reader.pages[:60]:
            pages.append(page.extract_text() or "")
        info = reader.metadata
    except Exception:
        raise ScrapeError("That PDF could not be read")
    raw = "\n\n".join(pages)
    raw = re.sub(r"-\n(?=[a-z])", "", raw)  # re-join hyphenated line breaks
    raw = re.sub(r"(?<![.!?:\n])\n(?!\n)", " ", raw)
    text = re.sub(r"[ \t]+", " ", raw).strip()[:MAX_TEXT_CHARS]
    if len(text.split()) < 40:
        raise ScrapeError("That PDF has no readable text (it may be a scan)")
    first_line = next((ln.strip() for ln in text.splitlines() if 12 <= len(ln.strip()) <= 200), urlparse(url).path.rsplit("/", 1)[-1])
    title = (getattr(info, "title", None) or first_line or "Untitled PDF").strip()
    m = DOI_RE.search(text[:5000])
    abstract = None
    am = re.search(r"\babstract\b[\s.:—-]*(.{200,2200}?)(?:\n\n|\bkeywords?\b|\b1\.?\s+introduction\b)", text[:8000], re.I | re.S)
    if am:
        abstract = " ".join(am.group(1).split())
    author = getattr(info, "author", None)
    return {
        "title": title[:300], "authors": _clean_authors([author]) if author else [], "year": _year_of(str(getattr(info, "creation_date", "") or "")) ,
        "venue": None, "doi": m.group(1) if m else None, "abstract": abstract, "keywords": [], "pdf_url": url, "headings": [], "text": text,
    }


def capture(url: str) -> dict:
    """Fetch and extract one address into a page record (without analysis)."""
    final_url, ctype, body, charset = fetch(url)
    if ctype == "application/pdf" or final_url.lower().split("?")[0].endswith(".pdf") or body[:5] == b"%PDF-":
        page = extract_pdf(body, final_url)
        kind = "pdf"
    elif ctype in ("text/plain", "text/markdown"):
        text = body.decode(charset or "utf-8", errors="replace")
        page = {"title": urlparse(final_url).path.rsplit("/", 1)[-1] or final_url, "authors": [], "year": None, "venue": None, "doi": None,
                "abstract": None, "keywords": [], "pdf_url": None, "headings": [], "text": text[:MAX_TEXT_CHARS]}
        kind = "text"
    elif ctype in ("", "text/html", "application/xhtml+xml") or "html" in ctype:
        enc = charset
        if not enc:
            m = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", body[:4096], re.I)
            enc = m.group(1).decode("ascii", "ignore") if m else "utf-8"
        try:
            html = body.decode(enc, errors="replace")
        except LookupError:
            html = body.decode("utf-8", errors="replace")
        page = extract_html(html, final_url)
        kind = "html"
    else:
        raise ScrapeError(f"This kind of file ({ctype or 'unknown'}) can't be read as an article")
    if len(page["text"].split()) < 40:
        raise ScrapeError("No readable article text was found on that page (it may need JavaScript or a login)")
    host = (urlparse(final_url).hostname or "").removeprefix("www.")
    return {**page, "url": final_url, "site": host, "kind": kind}


def from_text(text: str, title: str = "") -> dict:
    """A pasted passage treated as a page (for paywalled papers the scholar already has open)."""
    text = text.strip()[:MAX_TEXT_CHARS]
    if len(text.split()) < 25:
        raise ScrapeError("Paste at least a short paragraph of text")
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Pasted text")
    m = DOI_RE.search(text[:4000])
    return {"title": (title or first)[:200], "authors": [], "year": None, "venue": None, "doi": m.group(1) if m else None,
            "abstract": None, "keywords": [], "pdf_url": None, "headings": [], "text": text, "url": None, "site": "pasted text", "kind": "text"}


# ─── Analysis: core ideas, technologies, methods ──────────────────────────────
# (name, category, case-sensitive). Short acronyms must match in capitals to avoid false hits ("sum", "rag", "gan").
_TERMS: dict[str, list[str]] = {
    "AI & machine learning": [
        "transformer", "BERT", "GPT", "LLM", "large language model", "LSTM", "GRU", "CNN", "RNN", "GAN", "diffusion model", "autoencoder",
        "reinforcement learning", "deep learning", "machine learning", "neural network", "random forest", "SVM", "support vector machine",
        "XGBoost", "gradient boosting", "k-means", "PCA", "decision tree", "naive Bayes", "logistic regression", "transfer learning",
        "federated learning", "fine-tuning", "retrieval-augmented generation", "RAG", "attention mechanism", "embedding", "knowledge graph",
        "natural language processing", "NLP", "computer vision", "object detection", "YOLO", "ResNet", "U-Net", "Vision Transformer", "BM25", "TF-IDF",
        "Word2Vec", "prompt engineering", "explainable AI", "SHAP", "LIME", "anomaly detection", "clustering", "time series", "ARIMA", "Bayesian",
    ],
    "Frameworks & tools": [
        "TensorFlow", "PyTorch", "Keras", "scikit-learn", "Hugging Face", "OpenCV", "Pandas", "NumPy", "SciPy", "Matplotlib", "Spark", "Hadoop",
        "Kubernetes", "Docker", "React", "Node.js", "FastAPI", "Django", "Flask", "Spring Boot", "TypeScript", "JavaScript", "Python", "Java",
        "C++", "Rust", "MATLAB", "R", "SPSS", "NVivo", "Jupyter", "LangChain", "OpenAI", "Arduino", "Raspberry Pi", "ROS", "Simulink", "ANSYS",
    ],
    "Data, cloud & infrastructure": [
        "PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch", "Kafka", "SQLite", "Neo4j", "AWS", "Azure", "Google Cloud", "blockchain",
        "smart contract", "Internet of Things", "IoT", "edge computing", "cloud computing", "5G", "microservices", "serverless", "REST API",
        "GraphQL", "WebSocket", "digital twin", "big data", "data lake", "ETL", "quantum computing", "cybersecurity", "encryption", "zero trust",
    ],
    "Research methods": [
        "systematic review", "meta-analysis", "literature review", "case study", "randomized controlled trial", "randomised controlled trial",
        "survey", "questionnaire", "semi-structured interview", "focus group", "ethnography", "grounded theory", "thematic analysis",
        "content analysis", "mixed methods", "quasi-experiment", "longitudinal study", "cross-sectional", "ablation study", "cross-validation",
        "A/B test", "simulation", "regression analysis", "ANOVA", "t-test", "chi-square", "structural equation modelling", "factor analysis",
        "Delphi method", "action research", "design science", "user study", "usability testing", "think-aloud", "Likert", "PRISMA", "bibliometric",
        "finite element", "Monte Carlo", "sensitivity analysis", "triangulation", "purposive sampling", "stratified sampling",
    ],
    "Metrics": [
        "accuracy", "precision", "recall", "F1", "F1-score", "AUC", "ROC", "RMSE", "MAE", "MSE", "BLEU", "ROUGE", "perplexity", "latency",
        "throughput", "p-value", "effect size", "Cohen's d", "confidence interval", "R-squared", "Cronbach's alpha", "NDCG", "MRR", "IoU", "mAP",
        "false positive", "sensitivity", "specificity", "standard deviation", "Pearson correlation", "Spearman",
    ],
}
_DATASET_KNOWN = [
    "ImageNet", "MNIST", "CIFAR-10", "CIFAR-100", "COCO", "SQuAD", "GLUE", "SuperGLUE", "MS MARCO", "PubMed", "Wikipedia", "Common Crawl",
    "UCI", "Kaggle", "OpenStreetMap", "IMDB", "MIMIC", "Penn Treebank", "WikiText", "LibriSpeech", "Cityscapes", "KITTI", "TREC", "BEIR", "HumanEval",
]
_CAP_OK = {t for terms in _TERMS.values() for t in terms if len(t) <= 4 and t.upper() == t}

_CONTRIB = re.compile(r"\b(?:we|this (?:paper|study|work|article|research|thesis)|the (?:authors|present study|study))\s+(?:\w+\s+){0,2}?(propos\w+|present\w*|introduc\w+|develop\w*|design\w*|show\w*|demonstrat\w+|find|found|investigat\w+|examin\w+|argu\w+|evaluat\w+|conduct\w*|build|built|contribut\w+|report\w*)\b", re.I)
_FINDING = re.compile(r"\b(result|results|finding|findings|outperform\w*|improv\w+|reduc\w+|increas\w+|signific\w+|achiev\w+|indicate\w*|reveal\w*|suggest\w*|confirm\w*|higher|lower|compared (?:to|with))\b", re.I)
_LIMIT = re.compile(r"\b(limitation\w*|future work|future research|further research|drawback\w*|shortcoming\w*|not (?:been )?(?:addressed|explored|studied)|remains? (?:unclear|unknown|open|unexplored)|lack\w* of|restricted to|only (?:a )?(?:small|limited)|small sample|cannot (?:be )?generali[sz]ed|challenge\w*)\b", re.I)
_METHOD = re.compile(r"\b(method\w*|approach|algorithm|framework|pipeline|architecture|procedure|protocol|experiment\w*|sampl\w+|participants?|dataset|corpus|trained|implemented|collected|measured|analy[sz]ed|conducted)\b", re.I)
_NUM = re.compile(r"\d+(?:\.\d+)?\s?(?:%|percent|x\b|times\b|ms\b|seconds?\b)|\bp\s?[<=>]\s?0?\.\d+|\bn\s?=\s?\d+", re.I)
_NAMED = re.compile(r"\b(?:using|based on|built on|builds on|employ(?:s|ed|ing)?|utili[sz](?:e|es|ed|ing)|propos(?:e|es|ed)|introduc(?:e|es|ed)|called|named|termed)\s+(?:a |an |the |our )?([A-Z][\w\-]+(?:\s[A-Z][\w\-]+){0,3})")
_NAMED_SKIP = {"The", "This", "These", "Our", "We", "In", "It", "A", "An", "Section", "Figure", "Table", "However", "While", "For", "Using", "Based", "Their", "Such", "Each"}


def _term_hits(text: str) -> list[dict]:
    out = []
    for category, terms in _TERMS.items():
        for term in terms:
            if term in _CAP_OK:
                pattern = rf"(?<![\w\-]){re.escape(term)}(?![\w\-])"
                flags = 0
            else:
                pattern = rf"(?<![\w\-]){re.escape(term)}s?(?![\w\-])"
                flags = re.I
            n = len(re.findall(pattern, text, flags))
            if n:
                out.append({"name": term, "category": category, "count": n})
    out.sort(key=lambda d: (-d["count"], d["name"]))
    return out


def _trim(s: str, limit: int = 320) -> str:
    s = " ".join(s.split())
    return s if len(s) <= limit else s[: limit - 1].rsplit(" ", 1)[0] + "…"


def _pick(sents: list[str], pattern: re.Pattern, n: int, used: set[str], extra=None) -> list[str]:
    out = []
    for s in sents:
        if len(s.split()) < 7 or len(s.split()) > 60 or s in used:
            continue
        if pattern.search(s) and (extra is None or extra(s)):
            out.append(_trim(s))
            used.add(s)
        if len(out) >= n:
            break
    return out


def analyze(text: str, title: str = "", abstract: str = "") -> dict:
    """Extractive research profile of a text. Everything returned is quoted from, or counted in, the text itself."""
    body = (abstract + "\n\n" + text) if abstract and abstract not in text else text
    sents = [s for s in nlp.sentences(body) if len(s.split()) >= 6 and not _BOILER.search(s)]
    used: set[str] = set()
    hits = _term_hits(body)
    technologies = [h for h in hits if h["category"] in ("AI & machine learning", "Frameworks & tools", "Data, cloud & infrastructure")][:14]
    methods = [h for h in hits if h["category"] == "Research methods"][:10]
    metrics = [h for h in hits if h["category"] == "Metrics"][:10]

    datasets = []
    for name in _DATASET_KNOWN:
        if re.search(rf"(?<![\w\-]){re.escape(name)}(?![\w\-])", body):
            datasets.append(name)
    for m in re.finditer(r"\b(?:the\s+)?((?:[A-Z][A-Za-z0-9\-]+\s){0,3}[A-Z][A-Za-z0-9\-]+)\s+(?:dataset|corpus|benchmark|database)\b", body):
        cand = m.group(1).strip()
        if cand.split()[0] not in _NAMED_SKIP and cand not in datasets and len(cand) > 2:
            datasets.append(cand)
    named: list[str] = []
    for m in _NAMED.finditer(body):
        cand = m.group(1).strip()
        if cand.split()[0] in _NAMED_SKIP or cand in named or any(cand.lower() == h["name"].lower() for h in hits):
            continue
        named.append(cand)

    contributions = _pick(sents, _CONTRIB, 4, used)
    findings = _pick(sents, _FINDING, 5, used, extra=lambda s: bool(_NUM.search(s)) or len(s.split()) <= 38)
    limitations = _pick(sents, _LIMIT, 3, used)
    method_sents = _pick(sents, _METHOD, 3, used, extra=lambda s: any(h["name"].lower() in s.lower() for h in hits))
    central = [_trim(s) for s in nlp.top_sentences(body, 6, query=title or None) if s not in used and len(s.split()) >= 7][:5]
    core = []
    for s in contributions[:2] + central:
        if s not in core and len(core) < 5:
            core.append(s)
    return {
        "summary": " ".join(nlp.top_sentences(abstract or body, 3, query=title or None))[:900],
        "core_ideas": core,
        "contributions": contributions,
        "key_phrases": nlp.key_phrases(body, 10),
        "technologies": technologies,
        "methods": methods,
        "method_notes": method_sents,
        "datasets": datasets[:8],
        "metrics": metrics,
        "named_techniques": named[:8],
        "findings": findings,
        "limitations": limitations,
        "word_count": len(nlp.words(body)),
        "reading_minutes": max(1, round(len(nlp.words(body)) / 220)),
    }


# ─── Discovery ────────────────────────────────────────────────────────────────
def _arxiv(query: str, limit: int, client: httpx.Client) -> list[dict]:
    r = client.get("https://export.arxiv.org/api/query", params={"search_query": f"all:{query}", "max_results": limit, "sortBy": "relevance"})
    r.raise_for_status()
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in ET.fromstring(r.text).findall("a:entry", ns):
        title = " ".join((e.findtext("a:title", "", ns) or "").split())
        link = next((lk.get("href") for lk in e.findall("a:link", ns) if lk.get("title") == "pdf"), None) or e.findtext("a:id", "", ns)
        if title and link:
            out.append({"title": title, "url": link.replace("http://", "https://"), "snippet": _trim(" ".join((e.findtext("a:summary", "", ns) or "").split()), 280),
                        "source": "arXiv", "year": _year_of(e.findtext("a:published", "", ns))})
    return out


def _duckduckgo(query: str, limit: int, client: httpx.Client) -> list[dict]:
    r = client.post("https://html.duckduckgo.com/html/", data={"q": query})
    r.raise_for_status()
    out = []
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(?:.*?class="result__snippet"[^>]*>(.*?)</a>)?', r.text, re.S):
        href = m.group(1)
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href if href.startswith("http") else "https:" + href).query).get("uddg", [""])[0])
        if not href.startswith("http"):
            continue
        strip = lambda s: " ".join(re.sub(r"<[^>]+>", "", s or "").replace("&amp;", "&").replace("&#x27;", "'").replace("&quot;", '"').split())
        out.append({"title": strip(m.group(2)), "url": href, "snippet": _trim(strip(m.group(3)), 280), "source": "Web", "year": None})
        if len(out) >= limit:
            break
    return out


def search_web(query: str, limit: int = 10) -> tuple[list[dict], list[str]]:
    settings = get_settings()
    if not settings.research_online:
        return [], ["Web access is turned off on this server, so web search is unavailable. You can still paste text."]
    results: list[dict] = []
    warnings: list[str] = []
    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(timeout=settings.research_timeout_seconds, headers=headers, follow_redirects=True) as client:
        for name, fn in (("arXiv", _arxiv), ("Web search", _duckduckgo)):
            try:
                results += fn(query, limit, client)
            except Exception:
                warnings.append(f"{name} did not answer; try again or paste the addresses you already have.")
    seen: set[str] = set()
    unique = []
    for r in results:
        key = re.sub(r"\W+", "", r["title"].lower())[:80]
        if key and key not in seen:
            seen.add(key)
            unique.append(r)
    return unique[: limit * 2], warnings
