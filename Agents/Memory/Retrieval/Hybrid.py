from __future__ import annotations

from dataclasses import asdict, dataclass

import torch

from Agents.Memory.Embedding.Embedder import Embedder
from Agents.Memory.Index.TensorIndex import TensorIndex
from Agents.Memory.Records.MemoryItem import Kind, MemoryItem


@dataclass
class HybridWeights:
    alpha: float = 1.0
    beta: float = 0.5
    gamma: float = 0.3
    half_life: float = 3.0


@dataclass
class Scored:
    item: MemoryItem
    score: float
    semantic: float
    recency: float
    importance: float


class HybridRetriever:
    def __init__(self, embedder: Embedder, weights: HybridWeights | None = None,
                 index: TensorIndex | None = None,
                 agent_id: str = "base", session_id: str = "default") -> None:
        self.embedder = embedder
        self.weights = weights or HybridWeights()
        self.index = index if index is not None else TensorIndex(embedder.dim)
        self.agent_id = agent_id
        self.session_id = session_id or "default"
        self.items: dict[str, MemoryItem] = {}

    def add(self, item: MemoryItem) -> None:
        item.meta.setdefault("agent_id", self.agent_id)
        item.meta.setdefault("session_id", self.session_id)
        self.items[item.id] = item
        self.index.add([item.id], self.embedder.encode([item.text]),
                       payloads=[asdict(item)])

    def remove(self, item_id: str) -> None:
        if item_id in self.items:
            del self.items[item_id]
            self.index.remove(item_id)

    def hydrate_items(self) -> int:
        """Rebuild self.items from a persistent index's stored payloads.

        Returns number of items hydrated. No-op for in-memory indexes.
        """
        hydrate = getattr(self.index, "hydrate", None)
        if hydrate is None:
            return 0
        payloads = hydrate()
        n = 0
        for item_id, payload in payloads.items():
            try:
                item = MemoryItem(**payload)
            except Exception:
                continue
            self.items[item_id] = item
            n += 1
        return n

    def components(self, query: str, now: float) -> tuple[list[MemoryItem], torch.Tensor]:
        q = self.embedder.encode([query])
        sims = self.index.scores(q)[0]
        slots = [self.index.slot_of[i] for i in self.items]
        items = list(self.items.values())
        semantic = sims[slots].clamp(min=0.0)
        ages = torch.tensor([now - it.t for it in items], dtype=torch.float32)
        recency = 0.5 ** (ages.clamp(min=0) / self.weights.half_life)
        importance = torch.tensor([it.importance for it in items], dtype=torch.float32)
        return items, torch.stack([semantic, recency, importance], dim=-1)

    def search(self, query: str, now: float, k: int = 5,
               kinds: set[Kind] | None = None,
               mmr_lambda: float | None = None) -> list[Scored]:
        if not self.items:
            return []
        items, comp = self.components(query, now)
        w = torch.tensor([self.weights.alpha, self.weights.beta, self.weights.gamma],
                         dtype=torch.float32)
        total = comp @ w
        keep = [i for i, it in enumerate(items)
                if it.status == "active" and (kinds is None or it.kind in kinds)]
        order = sorted(keep, key=lambda i: -float(total[i]))
        if mmr_lambda is not None:
            order = self._mmr(items, order[: 4 * k], total, k, mmr_lambda)
        return [Scored(items[i], float(total[i]), *map(float, comp[i])) for i in order[:k]]

    def _mmr(self, items: list[MemoryItem], order: list[int], total: torch.Tensor, k: int,
             lam: float) -> list[int]:
        vecs = self.embedder.encode([items[i].text for i in order])
        picked: list[int] = []
        while order and len(picked) < k:
            def mmr(pos: int) -> float:
                redundancy = max((float(vecs[pos] @ vecs[p]) for p in picked), default=0.0)
                return lam * float(total[order[pos]]) - (1 - lam) * redundancy
            best = max((p for p in range(len(order)) if p not in picked), key=mmr, default=None)
            if best is None:
                break
            picked.append(best)
        return [order[p] for p in picked]
