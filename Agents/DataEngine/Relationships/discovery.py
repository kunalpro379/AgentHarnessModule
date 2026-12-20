"""Relationship discovery in three steps. A wrong join is never created automatically.

1. deterministic: column-name similarity + value overlap  -> status "proposed"
2. optional LLM confirmation                               -> "llm_confirmed" / "llm_rejected"
3. human approval (engine/API only, not an agent tool)     -> "approved"

The analytics engine only allows joins across datasets that have an *approved* relationship.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import pandas as pd

from Agents.DataEngine.Catalog.store import CatalogStore
from Agents.DataEngine.Lake.lake import DataLake

_JOINABLE = {"string", "integer"}
SAMPLE_LIMIT = 20000


class RelationshipDiscovery:
    def __init__(self, catalog: CatalogStore, lake: DataLake, *, min_overlap: float = 0.6,
                 min_name_similarity: float = 0.7) -> None:
        self.catalog = catalog
        self.lake = lake
        self.min_overlap = min_overlap
        self.min_name_similarity = min_name_similarity

    def discover(self, tenant_id: str) -> List[Dict[str, Any]]:
        profiles: List[Tuple[str, str, str, set, float]] = []   # dataset, column, dtype, values, uniqueness
        for d in self.catalog.list_datasets(tenant_id):
            cols = [c for c in self.catalog.columns(d["dataset_id"], d["version"]) if c["dtype"] in _JOINABLE]
            if not cols:
                continue
            df = self.lake.read_parquet(d["path"], columns=[c["name"] for c in cols]).head(SAMPLE_LIMIT)
            for c in cols:
                s = df[c["name"]].dropna().astype("string").str.strip().str.lower()
                if s.nunique() < 2:
                    continue
                profiles.append((d["name"], c["name"], c["dtype"], set(s.unique()), s.nunique() / max(1, len(s))))
        found: List[Dict[str, Any]] = []
        for i, (lds, lcol, ltype, lvals, luniq) in enumerate(profiles):
            for rds, rcol, rtype, rvals, runiq in profiles[i + 1:]:
                if lds == rds or ltype != rtype:
                    continue
                if max(luniq, runiq) < 0.9:           # at least one side must behave like a key
                    continue
                name_sim = SequenceMatcher(None, lcol, rcol).ratio()
                if name_sim < self.min_name_similarity:
                    continue
                overlap = len(lvals & rvals) / max(1, min(len(lvals), len(rvals)))
                if overlap < self.min_overlap:
                    continue
                score = round(0.4 * name_sim + 0.6 * overlap, 3)
                rel_id = self.catalog.upsert_relationship(tenant_id, lds, lcol, rds, rcol, score,
                                                          "deterministic", "proposed")
                found.append({"rel_id": rel_id, "left": f"{lds}.{lcol}", "right": f"{rds}.{rcol}",
                              "score": score, "name_similarity": round(name_sim, 3), "overlap": round(overlap, 3)})
        return sorted(found, key=lambda r: -r["score"])

    def confirm_with_llm(self, tenant_id: str, rel_id: str, ask: Callable[[str], str]) -> str:
        rel = next((r for r in self.catalog.relationships(tenant_id) if r["rel_id"] == rel_id), None)
        if rel is None:
            raise ValueError("unknown relationship")
        prompt = (f"Do {rel['left_dataset']}.{rel['left_column']} and {rel['right_dataset']}.{rel['right_column']} "
                  "refer to the same business entity key, so that joining on them is meaningful? Answer YES or NO.")
        verdict = (ask(prompt) or "").strip().upper()
        status = "llm_confirmed" if verdict.startswith("YES") else "llm_rejected"
        if rel["status"] in ("approved", "rejected"):
            return rel["status"]                     # LLM never overrides a human decision
        self.catalog.set_relationship_status(tenant_id, rel_id, status, method="deterministic+llm")
        return status

    def approve(self, tenant_id: str, rel_id: str, approved_by: str) -> bool:
        if not approved_by:
            raise ValueError("approved_by is required")
        return self.catalog.set_relationship_status(tenant_id, rel_id, "approved", approved_by)

    def reject(self, tenant_id: str, rel_id: str, rejected_by: str) -> bool:
        return self.catalog.set_relationship_status(tenant_id, rel_id, "rejected", rejected_by)

    def approved_pairs(self, tenant_id: str) -> Set[frozenset]:
        return {frozenset({(r["left_dataset"], r["left_column"]), (r["right_dataset"], r["right_column"])})
                for r in self.catalog.relationships(tenant_id, "approved")}
