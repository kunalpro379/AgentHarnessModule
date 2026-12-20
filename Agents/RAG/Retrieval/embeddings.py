"""Local embedding providers with LRU cache (HashingEmbedder + LocalTransformerEmbedder)."""
from __future__ import annotations

import hashlib
import math
import re
import threading
from collections import Counter, OrderedDict
from typing import List

from Agents.RAG.Domain.protocols import Embedder

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an the is are was were be been of for to in on at by with and or it this that what which "
    "do does did we you i our my me us please can could should would will".split()
)


def tokenize(text: str) -> List[str]:
    return _WORD_RE.findall((text or "").lower())


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _features(text: str) -> Counter[str]:
    words = [_stem(w) for w in tokenize(text) if w not in _STOP]
    feats: Counter[str] = Counter(words)
    feats.update(f"{a}_{b}" for a, b in zip(words, words[1:]))
    return feats


class HashingEmbedder:
    """Fast, deterministic, zero-network local embedder (unigram + bigram blake2b)."""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim
        self.name = f"hashing-{dim}"

    def embed_one(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        for feat, tf in _features(text).items():
            h = int.from_bytes(hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest(), "little")
            idx = h % self.dim
            sign = 1.0 if (h >> 63) & 1 else -1.0
            vec[idx] += sign * (1.0 + math.log(tf))
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            return vec
        return [v / norm for v in vec]

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed_one(t) for t in texts]


class LocalTransformerEmbedder:
    """On-premise SentenceTransformer embedder (local_files_only=True by default)."""

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        local_files_only: bool = True,
        device: str = "cpu",
    ) -> None:
        from sentence_transformers import SentenceTransformer

        self.name = model_name
        self._model = SentenceTransformer(model_name, device=device, local_files_only=local_files_only)
        self.dim = int(self._model.get_sentence_embedding_dimension() or 384)

    def embed_one(self, text: str) -> List[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        arr = self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [row.tolist() for row in arr]


class CachedEmbedder:
    """Thread-safe bounded LRU embedding cache wrapping any Embedder."""

    def __init__(self, inner: Embedder, max_entries: int = 4096) -> None:
        self.inner = inner
        self.dim = inner.dim
        self.name = f"cached({inner.name})"
        self.max_entries = max(64, max_entries)
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, List[float]] = OrderedDict()

    def embed_one(self, text: str) -> List[float]:
        key = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return hit
        vec = self.inner.embed_one(text)
        with self._lock:
            self._cache[key] = vec
            if len(self._cache) > self.max_entries:
                self._cache.popitem(last=False)
        return vec

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        keys = [hashlib.sha256((t or "").encode("utf-8")).hexdigest() for t in texts]
        results: List[List[float] | None] = [None] * len(texts)
        missing_idx: List[int] = []
        with self._lock:
            for i, k in enumerate(keys):
                hit = self._cache.get(k)
                if hit is not None:
                    self._cache.move_to_end(k)
                    results[i] = hit
                else:
                    missing_idx.append(i)
        if missing_idx:
            computed = self.inner.embed_batch([texts[i] for i in missing_idx])
            with self._lock:
                for idx, vec in zip(missing_idx, computed):
                    results[idx] = vec
                    self._cache[keys[idx]] = vec
                    if len(self._cache) > self.max_entries:
                        self._cache.popitem(last=False)
        return [r for r in results if r is not None]


def make_embedder(
    kind: str = "hashing",
    *,
    dim: int = 512,
    model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
    local_files_only: bool = True,
    cached: bool = True,
) -> Embedder:
    base: Embedder
    if str(kind).lower() == "transformer":
        try:
            base = LocalTransformerEmbedder(model_name=model_name, local_files_only=local_files_only)
        except Exception:
            base = HashingEmbedder(dim=dim)
    else:
        base = HashingEmbedder(dim=dim)
    return CachedEmbedder(base) if cached else base
