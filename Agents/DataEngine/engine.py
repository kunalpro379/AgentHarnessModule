"""DataEngine facade: one object that wires catalog, lake, ingestion, analytics, knowledge, semantics, viz.

Light by design: no model is loaded, DuckDB runs with few threads and a memory cap, ingestion uses one worker.
Tune with DATA_ENGINE_MEMORY_LIMIT (default 2GB) and DATA_ENGINE_THREADS (default 1).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from Agents.DataEngine.Analytics.engine import AnalyticsEngine
from Agents.DataEngine.Catalog.store import CatalogStore
from Agents.DataEngine.Ingestion.pipeline import IngestionPipeline
from Agents.DataEngine.Integration.rag_bridge import RagBridge
from Agents.DataEngine.Knowledge.index import KnowledgeChunk, KnowledgeSink, LocalKnowledgeIndex
from Agents.DataEngine.Lake.lake import DataLake
from Agents.DataEngine.Relationships.discovery import RelationshipDiscovery
from Agents.DataEngine.Semantic.layer import SemanticLayer
from Agents.DataEngine.Analytics.cube import CubeBuilder
from Agents.DataEngine.Viz.ava import AvaChartService
from Agents.DataEngine.Viz.dashboards import DashboardService


class _FanoutSink:
    def __init__(self, *sinks: KnowledgeSink) -> None:
        self.sinks = [s for s in sinks if s is not None]

    def add_chunks(self, chunks: list) -> None:
        for s in self.sinks:
            s.add_chunks(chunks)


class DataEngine:
    def __init__(self, root: str | Path, *, extractor_registry: Any = None, extra_sink: Optional[KnowledgeSink] = None,
                 row_cap: int = 1000, timeout_s: float = 30.0, memory_limit: str | None = None,
                 threads: int | None = None, charts: Any = None) -> None:
        self.root = Path(root)
        self.catalog = CatalogStore(self.root / "catalog.sqlite")
        self.lake = DataLake(self.root / "lake")
        self.knowledge = LocalKnowledgeIndex()
        self.ingestion = IngestionPipeline(self.catalog, self.lake, registry=extractor_registry,
                                           knowledge=_FanoutSink(self.knowledge, extra_sink))
        self.semantic = SemanticLayer(self.catalog)
        self.relationships = RelationshipDiscovery(self.catalog, self.lake)
        self.analytics = AnalyticsEngine(
            self.catalog, self.lake, self.relationships, row_cap=row_cap, timeout_s=timeout_s,
            memory_limit=memory_limit or os.environ.get("DATA_ENGINE_MEMORY_LIMIT", "2GB"),
            threads=threads or int(os.environ.get("DATA_ENGINE_THREADS", "1")))
        self.dashboards = DashboardService(self.catalog, self.analytics)
        self.cube = CubeBuilder(self)
        # Chart recommender (AVA -> GPT-Vis config). Without one, the deterministic chart rules are used.
        self.charts = charts if charts is not None else AvaChartService(llm=None)
        self.bridge = RagBridge(self)
        self._rebuild_index()

    # ------------------------------------------------------- analysis + charts
    def analyze(self, tenant_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        """Multi-dimensional analysis (group / rollup / cube / pivot, filters, share / growth / rank)."""
        return self.cube.run(tenant_id, spec)

    def profile(self, tenant_id: str, dataset: str) -> Dict[str, Any]:
        return self.cube.profile(tenant_id, dataset)

    def visualize(self, tenant_id: str, query_id: str, question: str = "") -> Dict[str, Any]:
        """Chart for a stored query result of THIS tenant: ``{chartType, config, engine, query_id, ...}``."""
        q = self.catalog.get_query(tenant_id, str(query_id or ""))
        if q is None:
            raise ValueError(f"unknown query_id {query_id!r} for this workspace; run execute_sql or analyze first")
        chart = self.charts.recommend(question or "Show this result", q["columns"], q["rows"])
        return {**chart, "query_id": query_id, "columns": q["columns"], "row_count": len(q["rows"]),
                "truncated": q["truncated"]}

    # ------------------------------------------------------- RAG integration
    def ingest_committed(self, tenant_id: str, *, document_id: str, title: str, file_name: str, blob: bytes,
                         suffix: str, chunks: Sequence[Any]) -> Dict[str, Any]:
        """Structured path of a reviewed knowledge upload (text stays with the RAG stack)."""
        return self.bridge.ingest_committed(tenant_id, document_id=document_id, title=title, file_name=file_name,
                                            blob=blob, suffix=suffix, chunks=chunks)

    def ingest_markdown_tables(self, tenant_id: str, source_name: str, markdown: str,
                               **metadata: Any) -> Dict[str, Any]:
        """Web/connector path: GFM tables found in already-fetched markdown become datasets.

        Same pipeline as uploads (Bronze + SHA-256 dedupe + typed Parquet + catalog); text is not indexed here.
        """
        import re

        import pandas as pd

        from Agents.RAG.Ingestion.library import markdown_tables

        found = markdown_tables(markdown or "")
        tables = []
        for t in found:
            if t["row_count"] < 2:
                continue
            name = re.sub(r"[^a-z0-9]+", "_", f"{source_name}_{t['title']}".lower()).strip("_")[:60] or "web_table"
            tables.append((name, pd.DataFrame(t["rows"], columns=t["columns"])))
        if not tables:
            return {"status": "no_tables", "datasets": []}
        return self.ingestion.ingest_extracted(tenant_id, f"{source_name}.md", (markdown or "").encode("utf-8"),
                                               tables, **metadata)

    def drop_document(self, tenant_id: str, document_id: str) -> Dict[str, Any]:
        """Remove what a retired knowledge document contributed: datasets, Parquet, Bronze, index entries."""
        dropped: List[str] = []
        kept: List[str] = []
        sources = self.catalog.sources_for_document(tenant_id, document_id)
        gone = {s["source_id"] for s in sources}
        for s in sources:
            for ds in self.catalog.datasets_for_source(tenant_id, s["source_id"]):
                if self.catalog.lineage_sources(tenant_id, ds["dataset_id"]) <= gone:
                    self.catalog.drop_dataset(tenant_id, ds["dataset_id"], ds["name"])
                    self.lake.drop_dataset_files(tenant_id, ds["name"])
                    dropped.append(ds["name"])
                else:
                    kept.append(ds["name"])            # also fed by another upload: keep, it still has data
            self.knowledge.remove_source(tenant_id, s["source_id"])
            self.lake.drop_bronze(tenant_id, s["source_id"])
            self.catalog.delete_source(tenant_id, s["source_id"])
        return {"dropped_datasets": dropped, "kept_datasets": kept}

    def datasets_for_documents(self, tenant_id: str, document_ids: Sequence[str]) -> Dict[str, List[str]]:
        return self.catalog.datasets_by_document(tenant_id, list(document_ids))

    def _rebuild_index(self) -> None:
        """The dataset/column index is derived from the catalog, so it survives restarts."""
        chunks: List[KnowledgeChunk] = []
        for d in self.catalog.all_datasets():
            chunks.append(KnowledgeChunk(d["tenant_id"], d["source_id"] or "", "dataset",
                                         f"Dataset {d['name']} with {d['row_count']} rows. {d.get('description') or ''}",
                                         ref=d["name"]))
            for c in self.catalog.columns(d["dataset_id"], d["version"]):
                chunks.append(KnowledgeChunk(d["tenant_id"], d["source_id"] or "", "column",
                                             f"Column {c['name'].replace('_', ' ')} in dataset {d['name']}",
                                             ref=f"{d['name']}.{c['name']}"))
        if chunks:
            self.knowledge.add_chunks(chunks)

    # ------------------------------------------------- discovery helpers
    def list_datasets(self, tenant_id: str) -> List[Dict[str, Any]]:
        rows = self.catalog.list_datasets(tenant_id)
        metas: Dict[str, Dict[str, Any]] = {}
        for sid in {d["source_id"] for d in rows if d.get("source_id")}:     # one lookup per source, not per dataset
            src = self.catalog.get_source(tenant_id, sid)
            metas[sid] = json.loads(src["metadata_json"]) if src and src.get("metadata_json") else {}
        out = []
        for d in rows:
            meta = metas.get(d.get("source_id") or "", {})
            out.append({"name": d["name"], "description": d["description"], "rows": d["row_count"],
                        "version": d["version"], "dataset_id": d["dataset_id"],
                        "document_id": meta.get("document_id", ""),
                        "document_title": meta.get("title") or meta.get("original_name") or ""})
        return out

    def dataset_schema(self, tenant_id: str, name: str) -> Dict[str, Any]:
        ds = self.catalog.get_dataset(tenant_id, name.lower())
        if ds is None:
            raise ValueError(f"unknown dataset {name!r}")
        latest = self.catalog.latest_version(ds["dataset_id"])
        return {"name": ds["name"], "version": latest["version"], "rows": latest["row_count"],
                "columns": self.catalog.columns(ds["dataset_id"], latest["version"]),
                "versions": [v["version"] for v in self.catalog.versions(ds["dataset_id"])],
                "lineage": [{"step": l["step"], "source_id": l["source_id"], "version": l["version"]}
                            for l in self.catalog.lineage(tenant_id, ds["dataset_id"])]}

    def close(self) -> None:
        self.ingestion.shutdown()
        try:
            self.charts.shutdown()
        except Exception:
            pass
        self.catalog.close()
