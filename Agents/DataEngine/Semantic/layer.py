"""Semantic layer: column synonyms and business metric definitions on top of the catalog."""
from __future__ import annotations

from typing import Any, Dict, List

from Agents.DataEngine.Catalog.store import CatalogStore
from Agents.DataEngine.Knowledge.index import tokenize

_AGGREGATIONS = {"sum", "avg", "min", "max", "count", "count_distinct", "none"}


class SemanticLayer:
    def __init__(self, catalog: CatalogStore) -> None:
        self.catalog = catalog

    def _dataset(self, tenant_id: str, name: str) -> Dict[str, Any]:
        ds = self.catalog.get_dataset(tenant_id, name)
        if ds is None:
            raise ValueError(f"unknown dataset {name!r}")
        return ds

    def _columns(self, ds: Dict[str, Any]) -> List[Dict[str, Any]]:
        latest = self.catalog.latest_version(ds["dataset_id"])
        return self.catalog.columns(ds["dataset_id"], latest["version"]) if latest else []

    def add_synonym(self, tenant_id: str, dataset: str, column: str, synonym: str) -> None:
        ds = self._dataset(tenant_id, dataset)
        if column not in {c["name"] for c in self._columns(ds)}:
            raise ValueError(f"dataset {dataset!r} has no column {column!r}")
        if not synonym.strip():
            raise ValueError("synonym must not be empty")
        self.catalog.add_synonym(tenant_id, ds["dataset_id"], column, synonym)

    def define_metric(self, tenant_id: str, name: str, dataset: str, formula: str, unit: str = "",
                      aggregation: str = "none", description: str = "") -> str:
        ds = self._dataset(tenant_id, dataset)
        agg = aggregation.lower()
        if agg not in _AGGREGATIONS:
            raise ValueError(f"aggregation must be one of {sorted(_AGGREGATIONS)}")
        if not name.strip() or not formula.strip():
            raise ValueError("metric name and formula are required")
        return self.catalog.upsert_metric(tenant_id, name.strip(), ds["dataset_id"], formula.strip(), unit, agg, description)

    def metrics(self, tenant_id: str) -> List[Dict[str, Any]]:
        names = {d["dataset_id"]: d["name"] for d in self.catalog.list_datasets(tenant_id)}
        return [{**m, "dataset": names.get(m["dataset_id"], "")} for m in self.catalog.metrics(tenant_id)]

    def search_columns(self, tenant_id: str, query: str, limit: int = 15) -> List[Dict[str, Any]]:
        q = set(tokenize(query))
        if not q:
            return []
        syn: Dict[tuple, List[str]] = {}
        for s in self.catalog.synonyms(tenant_id):
            syn.setdefault((s["dataset_id"], s["column_name"]), []).append(s["synonym"])
        hits: List[Dict[str, Any]] = []
        for d in self.catalog.list_datasets(tenant_id):
            dtoks = set(tokenize(d["name"] + " " + (d.get("description") or "")))
            for c in self.catalog.columns(d["dataset_id"], d["version"]):
                ctoks = set(tokenize(c["name"]))
                stoks = set(t for s in syn.get((d["dataset_id"], c["name"]), []) for t in tokenize(s))
                score = 3 * len(q & ctoks) + 2 * len(q & stoks) + 0.5 * len(q & dtoks) + \
                    0.5 * len(q & set(tokenize(c.get("description") or "")))
                if score > 0:
                    via = "name" if q & ctoks else ("synonym" if q & stoks else "dataset")
                    hits.append({"dataset": d["name"], "column": c["name"], "dtype": c["dtype"],
                                 "matched_via": via, "score": score})
        hits.sort(key=lambda h: -h["score"])
        return hits[:limit]
