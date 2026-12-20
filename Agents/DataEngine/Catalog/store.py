"""Catalog: SQLite metadata for sources, datasets, versions, columns, lineage, jobs, semantics, dashboards.

The catalog stores information ABOUT data, never the rows themselves (rows live in Parquet).
Every query is scoped by tenant_id inside this class.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
  source_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, filename TEXT, source_type TEXT,
  content_hash TEXT NOT NULL, bronze_path TEXT, received_at TEXT, metadata_json TEXT,
  UNIQUE(tenant_id, content_hash));
CREATE TABLE IF NOT EXISTS ingestion_jobs(
  job_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, source_id TEXT, status TEXT, kind TEXT,
  confidence REAL, warnings_json TEXT, error TEXT, result_json TEXT, created_at TEXT, finished_at TEXT);
CREATE TABLE IF NOT EXISTS datasets(
  dataset_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT,
  source_id TEXT, created_at TEXT, UNIQUE(tenant_id, name));
CREATE TABLE IF NOT EXISTS dataset_versions(
  dataset_id TEXT NOT NULL, version INTEGER NOT NULL, path TEXT, row_count INTEGER,
  schema_hash TEXT, content_hash TEXT, created_at TEXT, PRIMARY KEY(dataset_id, version));
CREATE TABLE IF NOT EXISTS dataset_columns(
  dataset_id TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, dtype TEXT,
  description TEXT, ordinal INTEGER, PRIMARY KEY(dataset_id, version, name));
CREATE TABLE IF NOT EXISTS lineage(
  lineage_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, source_id TEXT, dataset_id TEXT,
  version INTEGER, step TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS column_synonyms(
  tenant_id TEXT NOT NULL, dataset_id TEXT NOT NULL, column_name TEXT NOT NULL, synonym TEXT NOT NULL,
  PRIMARY KEY(tenant_id, dataset_id, column_name, synonym));
CREATE TABLE IF NOT EXISTS metrics(
  metric_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL, dataset_id TEXT,
  formula TEXT, unit TEXT, aggregation TEXT, description TEXT, UNIQUE(tenant_id, name));
CREATE TABLE IF NOT EXISTS relationships(
  rel_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, left_dataset TEXT, left_column TEXT,
  right_dataset TEXT, right_column TEXT, score REAL, method TEXT, status TEXT, approved_by TEXT,
  created_at TEXT, UNIQUE(tenant_id, left_dataset, left_column, right_dataset, right_column));
CREATE TABLE IF NOT EXISTS query_runs(
  query_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, sql TEXT, columns_json TEXT, rows_json TEXT,
  row_count INTEGER, truncated INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS dashboards(
  dashboard_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, title TEXT, spec_json TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS review_queue(
  item_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, job_id TEXT, reason TEXT, status TEXT, created_at TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class CatalogStore:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def _all(self, sql: str, args: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(args)).fetchall()]

    def _one(self, sql: str, args: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # ---------------------------------------------------------------- sources
    def find_source_by_hash(self, tenant_id: str, content_hash: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM sources WHERE tenant_id=? AND content_hash=?", (tenant_id, content_hash))

    def add_source(self, env: Any, bronze_path: str) -> None:
        with self._tx() as c:
            c.execute("INSERT INTO sources VALUES(?,?,?,?,?,?,?,?)",
                      (env.source_id, env.tenant_id, env.filename, env.source_type, env.content_hash,
                       bronze_path, env.received_at, json.dumps(env.metadata, default=str)))

    def get_source(self, tenant_id: str, source_id: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM sources WHERE tenant_id=? AND source_id=?", (tenant_id, source_id))

    def sources_for_document(self, tenant_id: str, document_id: str) -> List[Dict[str, Any]]:
        """Sources registered on behalf of a knowledge-base document (metadata.document_id)."""
        return self._all("SELECT * FROM sources WHERE tenant_id=? AND json_extract(metadata_json,'$.document_id')=?",
                         (tenant_id, document_id))

    def delete_source(self, tenant_id: str, source_id: str) -> None:
        with self._tx() as c:
            c.execute("DELETE FROM review_queue WHERE tenant_id=? AND job_id IN "
                      "(SELECT job_id FROM ingestion_jobs WHERE tenant_id=? AND source_id=?)",
                      (tenant_id, tenant_id, source_id))
            c.execute("DELETE FROM ingestion_jobs WHERE tenant_id=? AND source_id=?", (tenant_id, source_id))
            c.execute("DELETE FROM lineage WHERE tenant_id=? AND source_id=?", (tenant_id, source_id))
            c.execute("DELETE FROM sources WHERE tenant_id=? AND source_id=?", (tenant_id, source_id))

    def datasets_for_source(self, tenant_id: str, source_id: str) -> List[Dict[str, Any]]:
        return self._all("SELECT * FROM datasets WHERE tenant_id=? AND source_id=?", (tenant_id, source_id))

    def lineage_sources(self, tenant_id: str, dataset_id: str) -> set:
        return {r["source_id"] for r in self._all(
            "SELECT DISTINCT source_id FROM lineage WHERE tenant_id=? AND dataset_id=?", (tenant_id, dataset_id))}

    def datasets_by_document(self, tenant_id: str, document_ids: Sequence[str]) -> Dict[str, List[str]]:
        """document_id -> dataset names created from it (for citing data next to retrieved text)."""
        out: Dict[str, List[str]] = {}
        for did in document_ids:
            names = self._all(
                "SELECT DISTINCT d.name FROM datasets d JOIN sources s ON s.source_id=d.source_id AND s.tenant_id=d.tenant_id "
                "WHERE d.tenant_id=? AND json_extract(s.metadata_json,'$.document_id')=? ORDER BY d.name",
                (tenant_id, did))
            if names:
                out[did] = [n["name"] for n in names]
        return out

    def all_datasets(self) -> List[Dict[str, Any]]:
        return self._all("SELECT d.*, v.version, v.row_count, v.path FROM datasets d JOIN dataset_versions v "
                         "ON v.dataset_id=d.dataset_id AND v.version=(SELECT MAX(version) FROM dataset_versions "
                         "WHERE dataset_id=d.dataset_id)")

    def drop_dataset(self, tenant_id: str, dataset_id: str, name: str) -> None:
        with self._tx() as c:
            for table in ("dataset_columns", "dataset_versions"):
                c.execute(f"DELETE FROM {table} WHERE dataset_id=?", (dataset_id,))
            c.execute("DELETE FROM lineage WHERE tenant_id=? AND dataset_id=?", (tenant_id, dataset_id))
            c.execute("DELETE FROM column_synonyms WHERE tenant_id=? AND dataset_id=?", (tenant_id, dataset_id))
            c.execute("DELETE FROM metrics WHERE tenant_id=? AND dataset_id=?", (tenant_id, dataset_id))
            c.execute("DELETE FROM relationships WHERE tenant_id=? AND (left_dataset=? OR right_dataset=?)",
                      (tenant_id, name, name))
            c.execute("DELETE FROM datasets WHERE tenant_id=? AND dataset_id=?", (tenant_id, dataset_id))

    # ------------------------------------------------------------------- jobs
    def create_job(self, tenant_id: str, source_id: str) -> str:
        job_id = new_id("job")
        with self._tx() as c:
            c.execute("INSERT INTO ingestion_jobs(job_id,tenant_id,source_id,status,created_at) VALUES(?,?,?,?,?)",
                      (job_id, tenant_id, source_id, "queued", now()))
        return job_id

    def update_job(self, job_id: str, **fields: Any) -> None:
        allowed = {"status", "kind", "confidence", "warnings_json", "error", "result_json", "finished_at"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        with self._tx() as c:
            c.execute(f"UPDATE ingestion_jobs SET {', '.join(k + '=?' for k in sets)} WHERE job_id=?",
                      (*sets.values(), job_id))

    def get_job(self, tenant_id: str, job_id: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM ingestion_jobs WHERE tenant_id=? AND job_id=?", (tenant_id, job_id))

    def add_review_item(self, tenant_id: str, job_id: str, reason: str) -> str:
        item_id = new_id("rev")
        with self._tx() as c:
            c.execute("INSERT INTO review_queue VALUES(?,?,?,?,?,?)",
                      (item_id, tenant_id, job_id, reason, "pending", now()))
        return item_id

    def review_items(self, tenant_id: str, status: str = "pending") -> List[Dict[str, Any]]:
        return self._all("SELECT * FROM review_queue WHERE tenant_id=? AND status=? ORDER BY created_at",
                         (tenant_id, status))

    def resolve_review(self, tenant_id: str, item_id: str, status: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE review_queue SET status=? WHERE tenant_id=? AND item_id=?", (status, tenant_id, item_id))

    # --------------------------------------------------------------- datasets
    def get_dataset(self, tenant_id: str, name: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM datasets WHERE tenant_id=? AND name=?", (tenant_id, name))

    def get_dataset_by_id(self, tenant_id: str, dataset_id: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM datasets WHERE tenant_id=? AND dataset_id=?", (tenant_id, dataset_id))

    def create_dataset(self, tenant_id: str, name: str, description: str, source_id: str) -> Dict[str, Any]:
        ds = {"dataset_id": new_id("ds"), "tenant_id": tenant_id, "name": name,
              "description": description, "source_id": source_id, "created_at": now()}
        with self._tx() as c:
            c.execute("INSERT INTO datasets VALUES(:dataset_id,:tenant_id,:name,:description,:source_id,:created_at)", ds)
        return ds

    def add_version(self, dataset_id: str, version: int, path: str, row_count: int, schema_hash: str,
                    content_hash: str, columns: List[Dict[str, Any]]) -> None:
        with self._tx() as c:
            c.execute("INSERT INTO dataset_versions VALUES(?,?,?,?,?,?,?)",
                      (dataset_id, version, path, row_count, schema_hash, content_hash, now()))
            for i, col in enumerate(columns):
                c.execute("INSERT INTO dataset_columns VALUES(?,?,?,?,?,?)",
                          (dataset_id, version, col["name"], col["dtype"], col.get("description", ""), i))

    def latest_version(self, dataset_id: str) -> Optional[Dict[str, Any]]:
        return self._one("SELECT * FROM dataset_versions WHERE dataset_id=? ORDER BY version DESC LIMIT 1", (dataset_id,))

    def versions(self, dataset_id: str) -> List[Dict[str, Any]]:
        return self._all("SELECT * FROM dataset_versions WHERE dataset_id=? ORDER BY version", (dataset_id,))

    def columns(self, dataset_id: str, version: int) -> List[Dict[str, Any]]:
        return self._all("SELECT name,dtype,description FROM dataset_columns WHERE dataset_id=? AND version=? "
                         "ORDER BY ordinal", (dataset_id, version))

    def set_column_description(self, dataset_id: str, version: int, column: str, description: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE dataset_columns SET description=? WHERE dataset_id=? AND version=? AND name=?",
                      (description, dataset_id, version, column))

    def list_datasets(self, tenant_id: str) -> List[Dict[str, Any]]:
        rows = self._all("SELECT d.*, v.version, v.row_count, v.path FROM datasets d JOIN dataset_versions v "
                         "ON v.dataset_id=d.dataset_id AND v.version=(SELECT MAX(version) FROM dataset_versions "
                         "WHERE dataset_id=d.dataset_id) WHERE d.tenant_id=? ORDER BY d.name", (tenant_id,))
        return rows

    def add_lineage(self, tenant_id: str, source_id: str, dataset_id: str, version: int, step: str) -> None:
        with self._tx() as c:
            c.execute("INSERT INTO lineage VALUES(?,?,?,?,?,?,?)",
                      (new_id("lin"), tenant_id, source_id, dataset_id, version, step, now()))

    def lineage(self, tenant_id: str, dataset_id: str) -> List[Dict[str, Any]]:
        return self._all("SELECT * FROM lineage WHERE tenant_id=? AND dataset_id=? ORDER BY created_at",
                         (tenant_id, dataset_id))

    # ---------------------------------------------------------------- semantic
    def add_synonym(self, tenant_id: str, dataset_id: str, column: str, synonym: str) -> None:
        with self._tx() as c:
            c.execute("INSERT OR IGNORE INTO column_synonyms VALUES(?,?,?,?)",
                      (tenant_id, dataset_id, column, synonym.strip().lower()))

    def synonyms(self, tenant_id: str) -> List[Dict[str, Any]]:
        return self._all("SELECT * FROM column_synonyms WHERE tenant_id=?", (tenant_id,))

    def upsert_metric(self, tenant_id: str, name: str, dataset_id: str, formula: str, unit: str,
                      aggregation: str, description: str) -> str:
        existing = self._one("SELECT metric_id FROM metrics WHERE tenant_id=? AND name=?", (tenant_id, name))
        metric_id = existing["metric_id"] if existing else new_id("met")
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO metrics VALUES(?,?,?,?,?,?,?,?)",
                      (metric_id, tenant_id, name, dataset_id, formula, unit, aggregation, description))
        return metric_id

    def metrics(self, tenant_id: str) -> List[Dict[str, Any]]:
        return self._all("SELECT * FROM metrics WHERE tenant_id=? ORDER BY name", (tenant_id,))

    # ----------------------------------------------------------- relationships
    def upsert_relationship(self, tenant_id: str, left_ds: str, left_col: str, right_ds: str, right_col: str,
                            score: float, method: str, status: str) -> str:
        existing = self._one("SELECT rel_id,status FROM relationships WHERE tenant_id=? AND left_dataset=? AND "
                             "left_column=? AND right_dataset=? AND right_column=?",
                             (tenant_id, left_ds, left_col, right_ds, right_col))
        if existing:
            if existing["status"] == "proposed":
                with self._tx() as c:
                    c.execute("UPDATE relationships SET score=?, method=? WHERE rel_id=?",
                              (score, method, existing["rel_id"]))
            return existing["rel_id"]
        rel_id = new_id("rel")
        with self._tx() as c:
            c.execute("INSERT INTO relationships VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (rel_id, tenant_id, left_ds, left_col, right_ds, right_col, score, method, status, None, now()))
        return rel_id

    def set_relationship_status(self, tenant_id: str, rel_id: str, status: str, approved_by: Optional[str] = None,
                                method: Optional[str] = None) -> bool:
        with self._tx() as c:
            cur = c.execute("UPDATE relationships SET status=?, approved_by=COALESCE(?,approved_by), "
                            "method=COALESCE(?,method) WHERE tenant_id=? AND rel_id=?",
                            (status, approved_by, method, tenant_id, rel_id))
            return cur.rowcount > 0

    def relationships(self, tenant_id: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        if status:
            return self._all("SELECT * FROM relationships WHERE tenant_id=? AND status=? ORDER BY score DESC",
                             (tenant_id, status))
        return self._all("SELECT * FROM relationships WHERE tenant_id=? ORDER BY score DESC", (tenant_id,))

    # ------------------------------------------------------------- queries/viz
    def save_query(self, tenant_id: str, sql: str, columns: List[str], rows: List[List[Any]], truncated: bool) -> str:
        qid = new_id("q")
        with self._tx() as c:
            c.execute("INSERT INTO query_runs VALUES(?,?,?,?,?,?,?,?)",
                      (qid, tenant_id, sql, json.dumps(columns), json.dumps(rows, default=str),
                       len(rows), int(truncated), now()))
        return qid

    def get_query(self, tenant_id: str, query_id: str) -> Optional[Dict[str, Any]]:
        row = self._one("SELECT * FROM query_runs WHERE tenant_id=? AND query_id=?", (tenant_id, query_id))
        if row:
            row["columns"] = json.loads(row.pop("columns_json"))
            row["rows"] = json.loads(row.pop("rows_json"))
            row["truncated"] = bool(row["truncated"])
        return row

    def save_dashboard(self, tenant_id: str, title: str, spec: Dict[str, Any], dashboard_id: Optional[str] = None) -> str:
        did = dashboard_id or new_id("dash")
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO dashboards VALUES(?,?,?,?,?)",
                      (did, tenant_id, title, json.dumps(spec), now()))
        return did

    def get_dashboard(self, tenant_id: str, dashboard_id: str) -> Optional[Dict[str, Any]]:
        row = self._one("SELECT * FROM dashboards WHERE tenant_id=? AND dashboard_id=?", (tenant_id, dashboard_id))
        if row:
            row["spec"] = json.loads(row.pop("spec_json"))
        return row

    def list_dashboards(self, tenant_id: str) -> List[Dict[str, Any]]:
        return self._all("SELECT dashboard_id, title, created_at FROM dashboards WHERE tenant_id=? "
                         "ORDER BY created_at DESC", (tenant_id,))

    def close(self) -> None:
        with self._lock:
            self._conn.close()
