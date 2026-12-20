from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Protocol

import torch

_WORD_RE = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an the is are was were be been of for to in on at by with and or it this that what which "
    "do does did we you i our my me us please can could should would will".split()
)


class Embedder(Protocol):
    dim: int

    def encode(self, texts: list[str]) -> torch.Tensor: ...


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _features(text: str) -> Counter[str]:
    words = [_stem(w) for w in _WORD_RE.findall(text.lower()) if w not in _STOP]
    feats: Counter[str] = Counter(words)
    feats.update(f"{a}_{b}" for a, b in zip(words, words[1:]))
    return feats


def _bucket(feature: str, dim: int) -> tuple[int, float]:
    h = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest(), "little")
    return h % dim, (1.0 if (h >> 63) & 1 else -1.0)


class HashingEmbedder:
    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def encode(self, texts: list[str]) -> torch.Tensor:
        out = torch.zeros(len(texts), self.dim)
        for i, text in enumerate(texts):
            for feat, tf in _features(text).items():
                j, sign = _bucket(feat, self.dim)
                out[i, j] += sign * (1.0 + math.log(tf))
        return torch.nn.functional.normalize(out, dim=-1)
