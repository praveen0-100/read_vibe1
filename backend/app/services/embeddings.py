"""Sentence vectors for library search, computed on the server's CPU with the model in `app/assets/embedding`.

A text's vector is the average of its token vectors (Model2Vec), so a whole book is embedded in seconds even on a small
server. The model knows English only: `supports()` says whether a language can be embedded at all.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

DIM = 256
MODEL_ID = "potion-base-8M-int8"
_DIR = Path(__file__).resolve().parent.parent / "assets" / "embedding"
_lock = threading.Lock()
_model = None


def supports(language: str) -> bool:
    return language == "en"


def _load():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from tokenizers import Tokenizer

                tok = Tokenizer.from_file(str(_DIR / "tokenizer.json"))
                tok.no_padding()
                tok.no_truncation()
                _model = (tok, np.load(_DIR / "vectors.npy", mmap_mode="r"), tok.token_to_id("[UNK]"))
    return _model


def encode(texts: list[str]) -> np.ndarray:
    """One unit-length row per text. A text without any known word gets a zero row (it matches nothing)."""
    tok, vectors, unknown = _load()
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    for start in range(0, len(texts), 256):
        for i, enc in enumerate(tok.encode_batch(texts[start:start + 256], add_special_tokens=False), start):
            ids = [t for t in enc.ids if t != unknown]
            if ids:
                v = vectors[ids].astype(np.float32).mean(axis=0)
                out[i] = v / (np.linalg.norm(v) or 1.0)
    return out
