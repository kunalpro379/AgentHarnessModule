from __future__ import annotations

import torch


class NaiveIndex:
    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.ids: list[str] = []
        self.vectors: list[list[float]] = []

    def add(self, ids: list[str], vectors: torch.Tensor,
            payloads: list | None = None) -> None:
        for i, v in zip(ids, vectors.tolist()):
            self.ids.append(i)
            self.vectors.append(v)

    def remove(self, id_: str) -> None:
        j = self.ids.index(id_)
        del self.ids[j], self.vectors[j]

    def search(self, query: torch.Tensor, k: int) -> list[tuple[str, float]]:
        q = query.tolist()
        scored = []
        for id_, v in zip(self.ids, self.vectors):
            dot = 0.0
            for a, b in zip(q, v):
                dot += a * b
            scored.append((id_, dot))
        scored.sort(key=lambda p: -p[1])
        return scored[:k]

    def __len__(self) -> int:
        return len(self.ids)
