"""Ingestion pipeline: Bronze -> Extract -> Classify -> Silver -> Gold (+ knowledge chunks).

A mixed document (tables + prose) takes both paths under one source_id.
Low-confidence output is still registered but also lands in the review queue (job status needs_review).
"""
from __future__ import annotations

import io
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from Agents.DataEngine.Catalog.store import CatalogStore, now
from Agents.DataEngine.Contracts.envelope import IngestionEnvelope
from Agents.DataEngine.Ingestion.silver import dtype_label, frame_hash, schema_hash, to_silver
from Agents.DataEngine.Knowledge.index import KnowledgeChunk, KnowledgeSink, chunk_text
from Agents.DataEngine.Lake.lake import DataLake, slug, sql_name
from Agents.RAG.Ingestion.spreadsheet import SPREADSHEET_SUFFIXES, sniff_delimiter

logger = logging.getLogger("FinKosh.DataEngine.Ingestion")

TABULAR_SUFFIXES = set(SPREADSHEET_SUFFIXES)
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
STREAM_BYTES = 32 * 1024 * 1024
SAMPLE_ROWS = 50_000
_DAYFIRST_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d %b %Y", "%d-%b-%Y",
                     "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%Y/%m/%d", "%d/%m/%Y %H:%M:%S",
                     "%d/%m/%Y %H:%M"]


def _sq(s: str) -> str:
    """Single-quoted SQL string literal."""
    return "'" + str(s).replace("'", "''") + "'"


def _q(name: str) -> str:
    """Double-quoted SQL identifier."""
    return '"' + str(name).replace('"', '""') + '"'


_delimiter = sniff_delimiter


class IngestionPipeline:
    def __init__(self, catalog: CatalogStore, lake: DataLake, *, registry: Any = None,
                 knowledge: Optional[KnowledgeSink] = None, review_threshold: float = 0.5,
                 max_workers: int = 1) -> None:
        self.catalog = catalog
        self.lake = lake
        self._registry = registry
        self.knowledge = knowledge
        self.review_threshold = review_threshold
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="data-ingest")
        self.stream_bytes = STREAM_BYTES          # CSVs at least this big take the bounded-memory DuckDB path
        self.max_upload_bytes = MAX_UPLOAD_BYTES  # the job manager overrides this from INGEST_MAX_UPLOAD_MB
        self.memory_limit = "1GB"
        self.threads = 1

    @property
    def registry(self) -> Any:
        if self._registry is None:
            from Agents.DataEngine.Extraction import default_registry
            self._registry = default_registry()
        return self._registry

    # ------------------------------------------------------------- entry points
    def prepare(self, tenant_id: str, filename: str, blob: bytes, **metadata: Any) -> Dict[str, Any]:
        """Hash, dedupe, store Bronze, create the job. Cheap and synchronous."""
        if len(blob) > self.max_upload_bytes:
            raise ValueError(f"file is larger than {self.max_upload_bytes // (1024 * 1024)} MB")
        env = IngestionEnvelope.for_file(tenant_id, filename, blob, **metadata)
        dup = self.catalog.find_source_by_hash(env.tenant_id, env.content_hash)
        if dup:
            return {"status": "duplicate", "source_id": dup["source_id"], "job_id": None}
        path = self.lake.save_bronze(env.tenant_id, env.source_id, filename, blob)
        self.catalog.add_source(env, path)
        job_id = self.catalog.create_job(env.tenant_id, env.source_id)
        return {"status": "queued", "source_id": env.source_id, "job_id": job_id, "_env": env, "_blob": blob,
                "_bronze": path}

    def ingest(self, tenant_id: str, filename: str, blob: bytes, dataset_name: str | None = None,
               **metadata: Any) -> Dict[str, Any]:
        prep = self.prepare(tenant_id, filename, blob, **metadata)
        if prep["status"] == "duplicate":
            return prep
        return self._process(prep, dataset_name)

    def ingest_extracted(self, tenant_id: str, filename: str, blob: bytes, tables: List[Tuple[str, pd.DataFrame]], *,
                         blocks: Optional[List[Tuple[int, str]]] = None, index_text: bool = False,
                         register_low_confidence: bool = False, explicit_names: bool = True,
                         **metadata: Any) -> Dict[str, Any]:
        """Register tables that an upstream step (RAG staging, a crawler) already extracted.

        The original bytes still go to Bronze and are hashed for dedupe; nothing is extracted twice.
        By default text is NOT indexed here (the RAG stack owns text) and noisy tables are skipped.
        """
        prep = self.prepare(tenant_id, filename, blob, **metadata)
        if prep["status"] == "duplicate":
            return prep
        prep["_extracted"] = (list(tables), list(blocks or []), [])
        prep["_opts"] = {"index_text": index_text, "register_low_confidence": register_low_confidence,
                         "explicit_names": explicit_names}
        return self._process(prep, None)

    def submit(self, tenant_id: str, filename: str, blob: bytes, dataset_name: str | None = None,
               **metadata: Any) -> Dict[str, Any]:
        """Queue the heavy work; returns immediately with a job_id."""
        prep = self.prepare(tenant_id, filename, blob, **metadata)
        if prep["status"] == "duplicate":
            return prep
        self._pool.submit(self._process, prep, dataset_name)
        return {"status": "queued", "source_id": prep["source_id"], "job_id": prep["job_id"]}

    def process(self, prep: Dict[str, Any], dataset_name: str | None = None) -> Dict[str, Any]:
        """Run the heavy stages for a record returned by `prepare` (public entry for the job manager)."""
        return self._process(prep, dataset_name)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)

    # ------------------------------------------------------------------ worker
    def _process(self, prep: Dict[str, Any], dataset_name: str | None) -> Dict[str, Any]:
        env: IngestionEnvelope = prep["_env"]
        job_id = prep["job_id"]
        self.catalog.update_job(job_id, status="running")
        opts: Dict[str, Any] = prep.get("_opts") or {}
        suffix = Path(env.filename).suffix.lower()
        if (prep.get("_extracted") is None and suffix in (".csv", ".tsv") and prep.get("_bronze")
                and len(prep["_blob"]) >= self.stream_bytes):
            return self._stream_csv(prep, dataset_name)
        try:
            tables, blocks, extract_warnings = prep.get("_extracted") or self._extract(env.filename, prep["_blob"])
            kind = "mixed" if tables and blocks else ("structured" if tables else "unstructured")
            warnings = list(extract_warnings)
            confidences: List[float] = []
            datasets: List[Dict[str, Any]] = []
            skipped: List[str] = []
            stem = Path(env.filename).stem
            for i, (tname, raw_df) in enumerate(tables, start=1):
                silver, conf, warn = to_silver(raw_df)
                warnings += [f"{tname}: {w}" for w in warn]
                if silver.empty:
                    continue
                if not opts.get("register_low_confidence", True) and (
                        conf < self.review_threshold or len(silver) < 2 or silver.shape[1] < 2):
                    skipped.append(tname or str(i))     # noisy extracted table: keep it out of analytics
                    continue
                confidences.append(conf)
                if opts.get("explicit_names"):
                    name = sql_name(tname)
                elif dataset_name and len(tables) == 1:
                    name = sql_name(dataset_name)
                elif len(tables) == 1 and not tname:
                    name = sql_name(stem)
                else:
                    name = sql_name(f"{stem}_{tname}" if tname else f"{stem}_{i}")
                datasets.append(self._register(env, name, silver, conf))
            if skipped:
                warnings.append(f"{len(skipped)} low-quality table(s) were not registered: {', '.join(skipped[:5])}")
            self._link_segments(env, stem, extract_warnings, datasets)
            chunks = self._dataset_chunks(env, datasets)
            if opts.get("index_text", True):
                chunks = self._text_chunks(env, blocks) + chunks
            if chunks and self.knowledge is not None:
                self.knowledge.add_chunks(chunks)
            if not datasets and not blocks and not skipped:
                warnings.append("nothing extractable was found")
            confidence = round(min(confidences), 3) if confidences else (0.7 if blocks else 0.0)
            needs_review = (bool(confidences) and confidence < self.review_threshold) or \
                           (not confidences and not blocks and not skipped)
            if needs_review:
                reason = f"low confidence {confidence}: " + "; ".join(warnings[:3])
                self.catalog.add_review_item(env.tenant_id, job_id, reason)
            result = {"kind": kind, "datasets": datasets, "skipped_tables": len(skipped),
                      "text_chunks": sum(1 for c in chunks if c.kind == "text")}
            status = "needs_review" if needs_review else "done"
            self.catalog.update_job(job_id, status=status, kind=kind, confidence=confidence,
                                    warnings_json=json.dumps(warnings), result_json=json.dumps(result, default=str),
                                    finished_at=now())
            return {"status": status, "source_id": env.source_id, "job_id": job_id, "kind": kind,
                    "confidence": confidence, "warnings": warnings, **result}
        except Exception as exc:  # pipeline must record failure, never crash the worker
            logger.exception("ingestion failed for %s", env.filename)
            self.catalog.update_job(job_id, status="failed", error=f"{type(exc).__name__}: {exc}", finished_at=now())
            return {"status": "failed", "source_id": env.source_id, "job_id": job_id, "error": str(exc)}

    # ------------------------------------------------------------ large CSV
    @staticmethod
    def _cast_expr(col: str, kind: str, dayfirst: bool) -> str:
        raw = f"NULLIF(TRIM(CAST({_q(col)} AS VARCHAR)), '')"
        raw = f"CASE WHEN {raw} IN ('-', 'nan', 'None', 'NULL') THEN NULL ELSE {raw} END"
        if kind in ("integer", "double"):
            body = (f"regexp_replace(regexp_replace({raw}, '^\\((.*)\\)$', '\\1'), "
                    f"'[,\\s₹$€£`%]|(?i)rs\\.?|inr|usd', '', 'g')")
            num = f"(CASE WHEN regexp_matches({raw}, '^\\(.*\\)$') THEN -1 ELSE 1 END * TRY_CAST({body} AS DOUBLE))"
            if kind == "integer":
                return f"CASE WHEN {num} = ROUND({num}) THEN CAST({num} AS BIGINT) END"
            return num
        if kind == "timestamp":
            if dayfirst:                        # same rule as silver: non-ISO dates are read day-first
                fmts = "[" + ", ".join(_sq(f) for f in _DAYFIRST_FORMATS) + "]"
                return f"TRY_STRPTIME({raw}, {fmts})"
            return f"TRY_CAST({raw} AS TIMESTAMP)"
        return raw

    def _stream_csv(self, prep: Dict[str, Any], dataset_name: str | None) -> Dict[str, Any]:
        """Large CSV: infer types on a sample, let DuckDB stream the file into Parquet with bounded memory."""
        import duckdb
        import pyarrow.parquet as pq

        from Agents.DataEngine.Ingestion.silver import normalize_column_names

        env: IngestionEnvelope = prep["_env"]
        job_id = prep["job_id"]
        blob: bytes = prep["_blob"]
        self.catalog.update_job(job_id, status="running")
        try:
            suffix = Path(env.filename).suffix.lower()
            delim = _delimiter(blob, suffix)
            sample = pd.read_csv(io.BytesIO(blob), sep=delim, dtype=str, keep_default_na=False, na_values=[""],
                                 nrows=SAMPLE_ROWS)
            names = normalize_column_names(list(sample.columns))
            sample.columns = names
            silver, confidence, warnings = to_silver(sample)
            kinds = {c: dtype_label(silver[c]) for c in silver.columns}
            if not kinds:
                raise ValueError("table has no data after cleaning")
            iso = {c: bool(sample[c].dropna().astype(str).str.match(r"^\d{4}-\d{2}-\d{2}").mean() >= 0.99)
                   for c in kinds if kinds[c] == "timestamp"}
            name = sql_name(dataset_name or Path(env.filename).stem)
            ds = self.catalog.get_dataset(env.tenant_id, name)
            if ds is None:
                ds = self.catalog.create_dataset(env.tenant_id, name, f"{name}: columns {', '.join(list(kinds)[:12])}",
                                                 env.source_id)
                version, mode = 1, "new"
            else:
                latest = self.catalog.latest_version(ds["dataset_id"])
                version, mode = (latest["version"] if latest else 0) + 1, "new_version"
                warnings.append("large file stored as a new version (earlier versions are kept)")
            out_dir = self.lake.dataset_dir(env.tenant_id, name, version)
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / "part-001.parquet"
            src = (f"read_csv({_sq(prep['_bronze'])}, delim={_sq(delim)}, header=true, all_varchar=true, "
                   f"names=[{', '.join(_sq(n) for n in names)}], null_padding=true, strict_mode=false)")
            exprs = {c: self._cast_expr(c, k, not iso.get(c, True)) for c, k in kinds.items()}
            con = duckdb.connect(":memory:", config={"memory_limit": self.memory_limit, "threads": self.threads})
            try:
                con.execute("SET preserve_insertion_order=false")
                select = ", ".join(f"{e} AS {_q(c)}" for c, e in exprs.items())
                con.execute(f"COPY (SELECT {select} FROM {src}) TO {_sq(str(out))} "
                            f"(FORMAT PARQUET, ROW_GROUP_SIZE 100000, COMPRESSION ZSTD)")
                typed = [c for c, k in kinds.items() if k != "string"]
                bad: Dict[str, int] = {}
                if typed:
                    checks = ", ".join(f"COUNT(*) FILTER (WHERE ({self._cast_expr(c, 'string', False)}) IS NOT NULL "
                                       f"AND ({exprs[c]}) IS NULL) AS {_q(c)}" for c in typed)
                    row = con.execute(f"SELECT {checks} FROM {src}").fetchone()
                    bad = {c: int(v) for c, v in zip(typed, row) if v}
            finally:
                con.close()
            rows = pq.ParquetFile(str(out)).metadata.num_rows
            for c, n in bad.items():
                warnings.append(f"{n} value(s) in {c} could not be read as {kinds[c]} and were left empty")
            if bad and rows:
                confidence = round(confidence * max(0.0, 1 - sum(bad.values()) / (rows * max(1, len(kinds)))), 3)
            import hashlib
            sh = hashlib.sha256("|".join(f"{c}:{k}" for c, k in kinds.items()).encode()).hexdigest()[:16]
            cols = [{"name": c, "dtype": k, "description": ""} for c, k in kinds.items()]
            self.catalog.add_version(ds["dataset_id"], version, str(out), rows, sh, env.content_hash, cols)
            self.catalog.add_lineage(env.tenant_id, env.source_id, ds["dataset_id"], version, f"gold:{mode}:stream")
            dataset = {"name": name, "dataset_id": ds["dataset_id"], "version": version, "rows": rows, "mode": mode,
                       "columns": list(kinds), "confidence": confidence}
            if self.knowledge is not None:
                self.knowledge.add_chunks(self._dataset_chunks(env, [dataset]))
            needs_review = confidence < self.review_threshold
            if needs_review:
                self.catalog.add_review_item(env.tenant_id, job_id, f"low confidence {confidence}: "
                                             + "; ".join(warnings[:3]))
            result = {"kind": "structured", "datasets": [dataset], "skipped_tables": 0, "text_chunks": 0,
                      "streamed": True}
            status = "needs_review" if needs_review else "done"
            self.catalog.update_job(job_id, status=status, kind="structured", confidence=confidence,
                                    warnings_json=json.dumps(warnings), result_json=json.dumps(result, default=str),
                                    finished_at=now())
            return {"status": status, "source_id": env.source_id, "job_id": job_id, "kind": "structured",
                    "confidence": confidence, "warnings": warnings, **result}
        except Exception as exc:
            logger.exception("streamed ingestion failed for %s", env.filename)
            self.catalog.update_job(job_id, status="failed", error=f"{type(exc).__name__}: {exc}", finished_at=now())
            return {"status": "failed", "source_id": env.source_id, "job_id": job_id, "error": str(exc)}

    # ----------------------------------------------------------------- extract
    def _extract(self, filename: str, blob: bytes) -> Tuple[List[Tuple[str, pd.DataFrame]], List[Tuple[int, str]], List[str]]:
        """Every file kind goes to its own service (spreadsheet cells, Word tables, JSON records, Marker for PDFs)."""
        suffix = Path(filename).suffix.lower()
        if suffix in (".txt", ".dat", ".tudf", ".rpt", ""):
            # segmented record files (bureau exchange files etc.): one table per segment code
            from Agents.DataEngine.Ingestion import segmented
            delim = segmented.detect(blob)
            if delim:
                tables, warns = segmented.parse(blob, delim)
                if tables:
                    return tables, [], warns
        if suffix in TABULAR_SUFFIXES:          # spreadsheets are always read from their cells, whatever registry
            from Agents.DataEngine.Extraction.services import SpreadsheetService
            return self.frames(SpreadsheetService().extract(blob, suffix, filename))
        return self.frames(self.registry.extract(blob, suffix, filename))

    @staticmethod
    def frames(res: Any) -> Tuple[List[Tuple[str, pd.DataFrame]], List[Tuple[int, str]], List[str]]:
        """ExtractionResult -> ([(name hint, DataFrame of strings)], [(page, text)], warnings)."""
        tables: List[Tuple[str, pd.DataFrame]] = []
        for t in res.tables:
            cols = (t.raw or {}).get("columns")
            if not t.rows and not cols:
                continue
            df = pd.DataFrame(t.rows, columns=cols or None).astype("string")
            hint = (t.raw or {}).get("name") or t.title
            if not hint and not (len(res.tables) == 1 and t.sheet in (None, "Data")):
                hint = f"table_{len(tables) + 1}"
            # a single CSV / one-sheet "Data" table takes the file's name: no suffix
            if hint == "Data" and len(res.tables) == 1:
                hint = ""
            tables.append((slug(hint) if hint else "", df))
        blocks = [(b.page or 1, b.text) for b in res.text_blocks if b.text and b.text.strip()]
        return tables, blocks, list(res.warnings)

    def _link_segments(self, env: IngestionEnvelope, stem: str, extract_warnings: List[str],
                       datasets: List[Dict[str, Any]]) -> None:
        """Segmented record files: every child segment table joins its anchor table on group_no. That key comes from the
        file's own structure (line order), not from a guess, so the relationship is registered as approved."""
        import re as _re

        note = next((w for w in extract_warnings if w.startswith("segmented record file")), "")
        m = _re.search(r"anchor segment (\w+)", note)
        if not m or m.group(1) == "none":
            return
        anchor = sql_name(f"{stem}_{m.group(1).lower()}")
        if not any(d["name"] == anchor for d in datasets):
            return
        for d in datasets:
            if d["name"] != anchor and "group_no" in (d.get("columns") or []):
                rel = self.catalog.upsert_relationship(env.tenant_id, anchor, "group_no", d["name"], "group_no", 1.0,
                                                       "structural:segmented_file", "approved")
                self.catalog.set_relationship_status(env.tenant_id, rel, "approved", "ingestion:file_structure")

    # ---------------------------------------------------------------- register
    def _register(self, env: IngestionEnvelope, name: str, df: pd.DataFrame, confidence: float) -> Dict[str, Any]:
        tenant = env.tenant_id
        sh, fh = schema_hash(df), frame_hash(df)
        ds = self.catalog.get_dataset(tenant, name)
        mode = "new"
        if ds is None:
            desc = f"{name}: {len(df)} rows; columns {', '.join(df.columns[:12])}"
            ds = self.catalog.create_dataset(tenant, name, desc, env.source_id)
            version = 1
        else:
            latest = self.catalog.latest_version(ds["dataset_id"])
            if latest and latest["content_hash"] == fh:
                return {"name": name, "dataset_id": ds["dataset_id"], "version": latest["version"],
                        "rows": latest["row_count"], "mode": "duplicate", "confidence": confidence}
            version = (latest["version"] if latest else 0) + 1
            if latest and latest["schema_hash"] == sh:
                old = self.lake.read_parquet(latest["path"])
                df = pd.concat([old, df], ignore_index=True)
                fh = frame_hash(df)
                mode = "append"
            else:
                mode = "new_version"
        path = self.lake.write_parquet(tenant, name, version, df)
        cols = [{"name": c, "dtype": dtype_label(df[c]), "description": ""} for c in df.columns]
        self.catalog.add_version(ds["dataset_id"], version, path, len(df), sh, fh, cols)
        self.catalog.add_lineage(tenant, env.source_id, ds["dataset_id"], version, f"gold:{mode}")
        return {"name": name, "dataset_id": ds["dataset_id"], "version": version, "rows": len(df), "mode": mode,
                "columns": [c["name"] for c in cols], "confidence": confidence}

    # --------------------------------------------------------------- knowledge
    @staticmethod
    def _text_chunks(env: IngestionEnvelope, blocks: List[Tuple[int, str]]) -> List[KnowledgeChunk]:
        out: List[KnowledgeChunk] = []
        for page, text in blocks:
            for piece in chunk_text(text):
                out.append(KnowledgeChunk(env.tenant_id, env.source_id, "text", piece, page=page))
        return out

    @staticmethod
    def _dataset_chunks(env: IngestionEnvelope, datasets: List[Dict[str, Any]]) -> List[KnowledgeChunk]:
        out: List[KnowledgeChunk] = []
        for d in datasets:
            if d.get("mode") == "duplicate":
                continue
            cols = d.get("columns") or []
            out.append(KnowledgeChunk(env.tenant_id, env.source_id, "dataset",
                                      f"Dataset {d['name']} with {d['rows']} rows. Columns: {', '.join(cols)}",
                                      ref=d["name"]))
            for c in cols:
                out.append(KnowledgeChunk(env.tenant_id, env.source_id, "column",
                                          f"Column {c.replace('_', ' ')} in dataset {d['name']}", ref=f"{d['name']}.{c}"))
        return out
