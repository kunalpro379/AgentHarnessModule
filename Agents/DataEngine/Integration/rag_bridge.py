"""Bridge between the RAG upload/staging flow and the DataEngine.

One reviewed upload feeds two stores, each doing what it is best at:
  * unstructured text  -> existing RAG (chunks, embeddings, ACL, citations). Untouched by this module.
  * structured tables  -> DataEngine (versioned Parquet + catalog) so numbers are answered with SQL.

Only table chunks the reviewer kept are registered. A table whose row groups were partly excluded is skipped
(a partial table would give silently wrong totals). CSV/Excel files are ingested from the original bytes.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import pandas as pd

from Agents.DataEngine.Lake.lake import sql_name

logger = logging.getLogger("FinKosh.DataEngine.RagBridge")

from Agents.RAG.Ingestion.spreadsheet import SPREADSHEET_SUFFIXES

TABULAR_SUFFIXES = set(SPREADSHEET_SUFFIXES)
NATIVE_SUFFIXES = {".docx", ".json", ".md", ".txt"}          # read natively, no Marker
_ROW = re.compile(r"^\s*\|.*\|\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _get(chunk: Any, key: str, default: Any = None) -> Any:
    return chunk.get(key, default) if isinstance(chunk, dict) else getattr(chunk, key, default)


def _parse_md_table(content: str) -> Tuple[List[str], List[List[str]]]:
    lines = [l for l in content.splitlines() if _ROW.match(l)]
    if len(lines) < 2:
        return [], []
    cells = lambda l: [c.strip() for c in l.strip().strip("|").split("|")]
    header = cells(lines[0])
    body = [cells(l) for l in lines[1:] if not _SEP.match(l)]
    return header, [r + [""] * (len(header) - len(r)) for r in body]


def clean_tables(name: str, header: List[str], rows: List[List[str]]) -> Tuple[List[Tuple[str, pd.DataFrame]], List[str]]:
    """Run a Markdown/PDF table through the same detector as spreadsheets: section rows above the real header
    become the title, a numeric first row means no header, and Total/Subtotal rows are left out."""
    from Agents.RAG.Ingestion.spreadsheet import detect_tables, unique_columns

    tables, _notes = detect_tables([list(header)] + [list(r) for r in rows], name)
    out: List[Tuple[str, pd.DataFrame]] = []
    warnings: List[str] = []
    for i, t in enumerate(tables, start=1):
        if not t.rows:
            continue
        cols = unique_columns(t.columns)
        label = sql_name(f"{name}_{t.title}" if t.title else name)
        if len(tables) > 1 and not t.title:
            label = f"{label}_{i}"
        out.append((label, pd.DataFrame([r + [""] * (len(cols) - len(r)) for r in t.rows], columns=cols,
                                        dtype="string")))
        if t.dropped_totals:
            warnings.append(f"{label}: {t.dropped_totals} total row(s) left out so sums are not counted twice")
    return out, warnings


def tables_from_chunks(stem: str, chunks: Sequence[Any]) -> Tuple[List[Tuple[str, pd.DataFrame]], List[str]]:
    """Rebuild whole tables from reviewed PDF/DOCX table chunks. Returns (tables, warnings)."""
    groups: List[List[Any]] = []
    for c in chunks:
        if _get(c, "content_type") != "table":
            continue
        meta = _get(c, "meta") or {}
        prev = groups[-1][-1] if groups else None
        continues = (prev is not None and meta.get("row_start", 1) > 1
                     and (_get(prev, "meta") or {}).get("columns") == meta.get("columns")
                     and _get(prev, "page") == _get(c, "page"))
        if continues:
            groups[-1].append(c)
        else:
            groups.append([c])
    tables: List[Tuple[str, pd.DataFrame]] = []
    warnings: List[str] = []
    for n, grp in enumerate(groups, start=1):
        page = _get(grp[0], "page", 1)
        label = f"p{page}_t{n}"
        if not all(_get(c, "included", True) for c in grp):
            warnings.append(f"{label}: some row groups were excluded in review, table not registered")
            continue
        header: List[str] = []
        rows: List[List[str]] = []
        for c in grp:
            h, body = _parse_md_table(str(_get(c, "content", "")))
            header = header or h
            rows += body
        if header and rows:
            found, warn = clean_tables(f"{stem}_{label}", header, rows)
            tables.extend(found)
            warnings.extend(warn)
    return tables, warnings


class RagBridge:
    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def ingest_committed(self, tenant_id: str, *, document_id: str, title: str, file_name: str, blob: bytes,
                         suffix: str, chunks: Sequence[Any]) -> Dict[str, Any]:
        suffix = suffix.lower()
        meta = {"document_id": document_id, "title": title, "original_name": file_name}
        pipe = self.engine.ingestion
        # Dataset names carry a short document tag so a corrected re-upload never appends to (double counts) old data.
        tag = re.sub(r"[^a-z0-9]", "", str(document_id).lower().replace("doc_", ""))[:4]
        stem = sql_name(f"{title or Path(file_name).stem}_{tag}" if tag else (title or Path(file_name).stem))
        if suffix in TABULAR_SUFFIXES:
            res = pipe.ingest(tenant_id, f"{stem}{suffix}", blob, **meta)
        elif suffix == ".json":
            # JSON chunks are objects, not table rows: register the records only if the reviewer kept everything.
            if not all(_get(c, "included", True) for c in chunks):
                return {"status": "no_tables", "datasets": [],
                        "warnings": ["some JSON chunks were excluded in review; records were not registered"]}
            res = self._native(tenant_id, stem, file_name, blob, suffix, meta)
        else:
            tables, warnings = tables_from_chunks(stem, chunks)
            if not tables:
                return {"status": "no_tables", "datasets": [], "warnings": warnings}
            res = pipe.ingest_extracted(tenant_id, file_name, blob, tables, **meta)
            res.setdefault("warnings", []).extend(warnings)
        return res

    def ingest_upload(self, tenant_id: str, *, document_id: str, title: str, file_name: str, blob: bytes,
                      suffix: str, markdown: str = "") -> Dict[str, Any]:
        """Structured path of a direct (unreviewed) private upload from the user's Knowledge Base tab.

        Spreadsheets load from the original bytes; large ones go to the background worker (returns a job_id).
        Documents contribute the tables found in the Markdown the RAG extraction already produced, so nothing
        is extracted twice.
        """
        suffix = suffix.lower()
        meta = {"document_id": document_id, "title": title, "original_name": file_name}
        pipe = self.engine.ingestion
        tag = re.sub(r"[^a-z0-9]", "", str(document_id).lower().replace("doc_", ""))[:4]
        stem = sql_name(f"{title or Path(file_name).stem}_{tag}" if tag else (title or Path(file_name).stem))
        if suffix in TABULAR_SUFFIXES:
            if len(blob) >= pipe.stream_bytes:
                return pipe.submit(tenant_id, f"{stem}{suffix}", blob, **meta)
            return pipe.ingest(tenant_id, f"{stem}{suffix}", blob, **meta)
        if suffix in NATIVE_SUFFIXES:                 # Word tables / JSON records / Markdown tables, read natively
            return self._native(tenant_id, stem, file_name, blob, suffix, meta)
        if not markdown.strip():
            return {"status": "no_tables", "datasets": []}
        from Agents.RAG.Ingestion.library import markdown_tables
        import pandas as pd

        tables: List[Tuple[str, pd.DataFrame]] = []
        warnings: List[str] = []
        seen: Dict[str, int] = {}
        for t in markdown_tables(markdown):
            if t["row_count"] < 2:
                continue
            base = sql_name(f"{stem}_{t['title']}")[:56]       # nearest heading names the table (e.g. profit and loss)
            n = seen.get(base, 0)
            seen[base] = n + 1
            # markdown_tables names blank header cells col_N; blank them again so a one-cell section row
            # ("15 Depreciation and amortisation") is seen as a title, not as the header.
            header = ["" if c == f"col_{k + 1}" else c for k, c in enumerate(t["columns"])]
            found, warn = clean_tables(base if n == 0 else f"{base}_{n + 1}", header,
                                       [[str(r.get(c, "")) for c in t["columns"]] for r in t["rows"]])
            tables.extend(found)
            warnings.extend(warn)
        if not tables:
            return {"status": "no_tables", "datasets": [], "warnings": warnings}
        res = pipe.ingest_extracted(tenant_id, file_name, blob, tables, **meta)
        res.setdefault("warnings", []).extend(warnings)
        return res

    def _native(self, tenant_id: str, stem: str, file_name: str, blob: bytes, suffix: str,
                meta: Dict[str, Any]) -> Dict[str, Any]:
        pipe = self.engine.ingestion
        tables, _blocks, warnings = pipe.frames(pipe.registry.extract(blob, suffix, file_name))
        tables = [(sql_name(f"{stem}_{n}" if n else stem), df) for n, df in tables]
        if not tables:
            return {"status": "no_tables", "datasets": [], "warnings": warnings}
        res = pipe.ingest_extracted(tenant_id, file_name, blob, tables, **meta)
        res.setdefault("warnings", []).extend(w for w in warnings if w not in res["warnings"])
        return res

    def drop_document(self, tenant_id: str, document_id: str) -> Dict[str, Any]:
        return self.engine.drop_document(tenant_id, document_id)
