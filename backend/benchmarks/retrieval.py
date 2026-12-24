"""How well does library search find the right passage, and do answers cite it? Measured on public question sets.

    cd backend
    .venv/Scripts/python -m benchmarks.retrieval            # retrieval on held-out questions, writes results/retrieval.{json,md}
    .venv/Scripts/python -m benchmarks.retrieval --tune     # the development questions MEANING_WEIGHT was chosen on
    .venv/Scripts/python -m benchmarks.retrieval --answers 100   # answers and citations (uses the configured AI models)

It runs the app's own code (indexing, `library_search.search`, `library_answer.answer`) on a temporary database, so the numbers
describe the product and not a separate experiment.

  SQuAD 2.0 dev   35 Wikipedia articles loaded as one reader's library of 35 books. Questions were written while looking at the
                  paragraph, so they reuse its words: the easy case for word matching.
  NFCorpus        3,633 medical abstracts, questions in everyday language: the hard case, few shared words.

Development and test questions never mix: SQuAD questions from the first 24 articles and the NFCorpus dev split are for tuning only;
everything reported uses SQuAD questions from the other 11 articles and the NFCorpus test split.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
from collections import Counter
import tempfile
import time
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
RESULTS = HERE / "results"
SQUAD = "https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v2.0.json"
NFCORPUS = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/nfcorpus.zip"
SEED = 7
DEV_ARTICLES = 24
METHODS = ("keyword", "meaning", "hybrid")
NAMES = {"keyword": "BM25 (words)", "meaning": "Embeddings (meaning)", "hybrid": "Combined (used by the app)"}


def fetch(url: str, name: str) -> Path:
    CACHE.mkdir(exist_ok=True)
    path = CACHE / name
    if not path.exists():
        print("downloading", url)
        part = path.with_suffix(".part")
        urllib.request.urlretrieve(url, part)
        part.rename(path)
    return path


def setup():
    folder = tempfile.mkdtemp(prefix="readvibe-bench-")
    os.environ["READVIBE_DATABASE_URL"] = f"sqlite:///{Path(folder, 'bench.db').as_posix()}"
    os.environ["READVIBE_STORAGE_DIR"] = folder
    from app import database, models

    database.init_db()
    return database.SessionLocal(), models


def add_library(db, models, owner: str, books: list[tuple[str, list[tuple[str, str]]]]) -> list[str]:
    from app.services import library_search

    db.add(models.User(id=owner, name=owner, email=f"{owner}@example.com", password_hash="x"))
    db.commit()
    ids = []
    for title, chapters in books:
        doc = models.Document(owner_id=owner, title=title, status="ready", doc_type="BOOK")
        doc.chapters.extend(models.Chapter(position=i, title=name, content=text, word_count=len(text.split())) for i, (name, text) in enumerate(chapters))
        db.add(doc)
        db.flush()
        ids.append(doc.id)
    db.commit()
    library_search.ensure_indexed(db, owner)
    return ids


def squad(db, models, dev: bool):
    articles = json.loads(fetch(SQUAD, "squad-dev-v2.0.json").read_text("utf-8"))["data"]
    flat = [[" ".join(p["context"].split()) for p in a["paragraphs"]] for a in articles]
    ids = add_library(db, models, "squad", [(a["title"].replace("_", " "), [("Article", "\n\n".join(ps))]) for a, ps in zip(articles, flat)])
    spans = defaultdict(list)  # (document) -> passages in order, to know which paragraphs each covers
    P = models.Passage
    for p in db.query(P).filter(P.owner_id == "squad").order_by(P.document_id, P.position):
        spans[p.document_id].append(p)
    questions = []
    for n, a in enumerate(articles):
        if (n < DEV_ARTICLES) != dev:
            continue
        for i, para in enumerate(a["paragraphs"]):
            for qa in para["qas"]:
                if qa["is_impossible"]:
                    continue
                answers = {" ".join(x["text"].split()) for x in qa["answers"]}
                gold = set()
                row = spans[ids[n]]
                for j, p in enumerate(row):
                    end = row[j + 1].paragraph_index if j + 1 < len(row) else 10**9
                    if p.paragraph_index <= i <= end and any(x in p.text for x in answers):
                        gold.add(p.id)
                if gold:
                    questions.append({"q": qa["question"].strip(), "gold": gold, "answers": sorted(answers)})
    random.Random(SEED).shuffle(questions)
    return "squad", questions, lambda hit: hit.passage_id


def nfcorpus(db, models, dev: bool):
    z = zipfile.ZipFile(fetch(NFCORPUS, "nfcorpus.zip"))
    rows = lambda name: z.read(f"nfcorpus/{name}").decode("utf-8").splitlines()  # noqa: E731
    corpus = [json.loads(line) for line in rows("corpus.jsonl")]
    add_library(db, models, "nfcorpus", [("Medical abstracts", [(c["title"][:300], f"{c['title']}\n\n{c['text']}") for c in corpus])])  # one abstract per chapter
    by_key = {c["_id"]: i for i, c in enumerate(corpus)}
    text = {q["_id"]: q["text"] for q in map(json.loads, rows("queries.jsonl"))}
    gold = defaultdict(set)
    for line in rows(f"qrels/{'dev' if dev else 'test'}.tsv")[1:]:
        q, d, score = line.split("\t")
        if int(score) > 0:
            gold[q].add(by_key[d])
    return "nfcorpus", [{"q": text[q], "gold": g} for q, g in sorted(gold.items())], lambda hit: hit.chapter_index


def ranks(keys: list[str], gold: set) -> tuple[float, float, float]:
    """hit@1, hit@5, reciprocal rank (first 10)."""
    keys = list(dict.fromkeys(keys))
    first = next((i for i, k in enumerate(keys[:10]) if k in gold), None)
    return (float(first == 0), float(first is not None and first < 5), 0.0 if first is None else 1 / (first + 1))


def interval(values: list[float]) -> tuple[float, float]:
    """95 % bootstrap confidence interval of the mean."""
    rng = random.Random(SEED)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(1000))
    return means[25], means[974]


def measure(db, owner, questions, key) -> dict:
    from app.services import library_search

    out = {}
    for method in METHODS:
        started = time.perf_counter()
        scores = [ranks([key(h) for h in library_search.search(db, owner, q["q"], 30, method=method, translate_query=False)[0]], q["gold"]) for q in questions]
        ms = (time.perf_counter() - started) / len(questions) * 1000
        cols = list(zip(*scores))
        out[method] = {"hit@1": statistics.fmean(cols[0]), "hit@5": statistics.fmean(cols[1]), "mrr@10": statistics.fmean(cols[2]),
                       "hit@5_ci": interval(cols[1]), "mrr@10_ci": interval(cols[2]), "ms_per_question": ms, "_mrr": cols[2]}
    for method in ("keyword", "meaning"):  # paired: the same questions, so the difference is what matters
        diff = [a - b for a, b in zip(out["hybrid"]["_mrr"], out[method]["_mrr"])]
        out[f"hybrid_minus_{method}"] = {"mrr@10": statistics.fmean(diff), "ci": interval(diff)}
    for method in METHODS:
        del out[method]["_mrr"]
    return out


def tune(db, models, sets) -> None:
    from sqlalchemy import select

    from app.models import Passage
    from app.services import library_search as ls

    weights = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0]
    print(f"{'':10} " + " ".join(f"w={w:<5}" for w in weights) + "  (MRR@10 on development questions)")
    for load in sets:
        owner, questions, _ = load(db, models, True)
        questions = questions[:200]
        chapter_of = dict(db.execute(select(Passage.id, Passage.chapter_index).where(Passage.owner_id == owner)).all())
        where = [Passage.owner_id == owner]
        pairs = []
        for q in questions:
            words, meaning = ls._wording(db, where, q["q"]), ls._meaning(db, where, q["q"])
            pairs.append((words, {p: s for p, s in meaning.items() if s >= ls.MIN_COSINE or p in words}, q["gold"]))
        name = (lambda p: p) if owner == "squad" else chapter_of.get
        row = [statistics.fmean(ranks([name(p) for p, _ in ls.blend(w, m, x)[:30]], g)[2] for w, m, g in pairs) for x in weights]
        print(f"{owner:10} " + " ".join(f"{v:.3f}  " for v in row) + f" n={len(questions)}")


def answers(db, models, count: int) -> dict:
    """Ask the app `count` held-out SQuAD questions. The right source is known, so citations can be checked mechanically."""
    from app.services import library_answer, llm

    owner, questions, _ = squad(db, models, False)
    rows = []
    for q in questions[:count]:
        events: list[dict] = []
        library_answer.answer(db, owner, q["q"], document_ids=None, history=[], reply_language="en", emit=events.append)
        done, sources = events[-1], events[0]["sources"]
        texts = {s["n"]: s for s in sources}
        gold_text = {p.text for p in db.query(models.Passage).filter(models.Passage.id.in_(q["gold"]))}
        cited = [texts[n]["text"] in gold_text for n in done["cited"]]
        holds = [any(a.lower() in texts[n]["text"].lower() for a in q["answers"]) for n in done["cited"]]
        rows.append({"model": "none" if done["engine"] == "local" else llm.provider_name(), "engine": "local" if done["engine"] == "local" else "ai", "retrieved": any(s["text"] in gold_text for s in sources),
                     "has_citation": bool(cited), "cites_right": any(cited), "precision": statistics.fmean(holds) if holds else None,
                     "answer": any(a.lower() in done["answer"].lower() for a in q["answers"])})
        print(f"\r{len(rows)}/{count} {llm.provider_name()}   ", end="", flush=True)
    print()
    out = {}
    for engine in ("ai", "local"):
        part = [r for r in rows if r["engine"] == engine]
        if part:
            precision = [r["precision"] for r in part if r["precision"] is not None]
            out[engine] = {"questions": len(part), "models": dict(Counter(r["model"] for r in part)), "right_passage_retrieved": statistics.fmean(r["retrieved"] for r in part),
                           "answer_contains_expected_text": statistics.fmean(r["answer"] for r in part), "has_citation": statistics.fmean(r["has_citation"] for r in part),
                           "cites_the_right_passage": statistics.fmean(r["cites_right"] for r in part),
                           "citation_precision": statistics.fmean(precision) if precision else None}
    return out


def table(name: str, n: int, r: dict) -> str:
    lines = [f"### {name} ({n} questions)", "", "| Method | Right passage first | In the top 5 | MRR@10 (95 % interval) | Time per question |", "| --- | --- | --- | --- | --- |"]
    for m in METHODS:
        x = r[m]
        lines.append(f"| {NAMES[m]} | {x['hit@1']:.1%} | {x['hit@5']:.1%} | {x['mrr@10']:.3f} ({x['mrr@10_ci'][0]:.3f} to {x['mrr@10_ci'][1]:.3f}) | {x['ms_per_question']:.0f} ms |")
    lines.append("")
    for m in ("keyword", "meaning"):
        d = r[f"hybrid_minus_{m}"]
        sure = "a clear gain" if d["ci"][0] > 0 else "a clear loss" if d["ci"][1] < 0 else "within chance"
        lines.append(f"- Combined minus {NAMES[m]}: {d['mrr@10']:+.3f} MRR (95 % interval {d['ci'][0]:+.3f} to {d['ci'][1]:+.3f}), {sure}.")
    return "\n".join(lines) + "\n"


def report(data: dict) -> str:
    out = ["# Library search: measured results", "", f"Produced by `python -m benchmarks.retrieval` with model `{data['model']}` and meaning weight {data['meaning_weight']}. "
           "The weight was chosen on separate development questions; see the script for how the two are kept apart.", ""]
    for key, name in (("squad_100", "SQuAD 2.0, 100-question sample"), ("squad", "SQuAD 2.0, all held-out questions"), ("nfcorpus", "NFCorpus test split (everyday questions, medical texts)")):
        if key in data:
            out.append(table(name, data[key]["questions"], data[key]))
    if data.get("answers"):
        out += ["### Answers and citations (SQuAD 2.0, held-out questions)", "",
                "| Answer written by | Questions | Right passage retrieved | Answer contains the expected text | Cites the right passage | Citation precision |", "| --- | --- | --- | --- | --- | --- |"]
        for engine, a in data["answers"].items():
            p = a["citation_precision"]
            out.append(f"| {'AI model' if engine == 'ai' else 'Word-for-word quotes (no AI model)'} | {a['questions']} | {a['right_passage_retrieved']:.1%} | {a['answer_contains_expected_text']:.1%} | "
                       f"{a['cites_the_right_passage']:.1%} | {'–' if p is None else f'{p:.1%}'} |")
        for a in data["answers"].values():
            out += ["", "Written by " + ", ".join(f"{m} ({n})" for m, n in a["models"].items()) + ". The app moves to the next model when one reaches its request limit, so this is a mix."] if len(a["models"]) > 1 else []
        out += ["", "Citation precision is the share of cited passages that contain the expected answer text. An answer in other words counts as "
                "wrong in the fourth column, so that column is a lower bound."]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tune", action="store_true")
    ap.add_argument("--set", choices=("squad", "nfcorpus"), help="only this question set")
    ap.add_argument("--answers", type=int, default=0, metavar="N")
    args = ap.parse_args()
    sets = [f for f in (squad, nfcorpus) if args.set in (None, f.__name__)]
    db, models = setup()
    if args.tune:
        return tune(db, models, sets)
    from app.services import embeddings, library_search

    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / "retrieval.json"
    new = dict(model=embeddings.MODEL_ID, meaning_weight=library_search.MEANING_WEIGHT, seed=SEED)
    if args.answers:
        new["answers"] = answers(db, models, args.answers)
    else:
        for load in sets:
            owner, questions, key = load(db, models, False)
            if owner == "squad":
                new["squad_100"] = {"questions": 100, **measure(db, owner, questions[:100], key)}
            new[owner] = {"questions": len(questions), **measure(db, owner, questions, key)}
    data = {**(json.loads(path.read_text("utf-8")) if path.exists() else {}), **new}  # read late: the sets may be measured side by side
    path.write_text(json.dumps(data, indent=2), "utf-8")
    text = report(data)
    (RESULTS / "retrieval.md").write_text(text, "utf-8")
    print(text)


if __name__ == "__main__":
    main()
