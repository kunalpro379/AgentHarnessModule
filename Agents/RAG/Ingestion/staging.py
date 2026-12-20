"""Review-before-index staging area for knowledge uploads.

Flow: ``stage`` (extract + chunk, nothing embedded) -> review/edit/delete chunks ->
``commit`` (embed only included chunks, write to the knowledge base).
Raw files and chunk drafts live on local disk, never in the database.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from Agents.RAG.Ingestion import specialized_chunkers as sc
from Agents.RAG.Ingestion.contextual_engine import (
    StagedChunk,
    apply_exclude_prompt,
    chunk_json,
    chunk_pages,
    chunk_tabular,
    enrich_chunks,
    validate_chunks,
)
from Agents.RAG.Ingestion.document_extract import extract_document

from Agents.RAG.Ingestion.spreadsheet import SPREADSHEET_SUFFIXES

TABULAR = set(SPREADSHEET_SUFFIXES)
SUPPORTED = ({".pdf", ".docx", ".md", ".txt", ".json", ".png", ".jpg", ".jpeg"} | TABULAR
             | sc.SQL_SUFFIXES | sc.EMAIL_SUFFIXES | sc.TRANSCRIPT_SUFFIXES | sc.AUDIO_SUFFIXES)
_SID = re.compile(r"^st_[0-9a-f]{12}$")


class StagingError(ValueError):
    pass


class StagingStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ paths
    def _dir(self, org: str, sid: str) -> Path:
        if not _SID.match(sid):
            raise StagingError("Invalid staging id.")
        safe_org = re.sub(r"[^A-Za-z0-9_-]", "_", org or "none")
        return self.root / safe_org / sid

    def _state_path(self, org: str, sid: str) -> Path:
        return self._dir(org, sid) / "state.json"

    def _load(self, org: str, sid: str) -> Dict[str, Any]:
        p = self._state_path(org, sid)
        if not p.is_file():
            raise StagingError("Upload not found.")
        return json.loads(p.read_text(encoding="utf-8"))

    def _save(self, org: str, sid: str, state: Dict[str, Any]) -> None:
        state["updated_at"] = time.time()
        p = self._state_path(org, sid)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    @staticmethod
    def _summary(state: Dict[str, Any]) -> Dict[str, Any]:
        ch = state["chunks"]
        return {
            "id": state["id"], "file_name": state["file_name"], "suffix": state["suffix"],
            "engine": state["engine"], "page_count": state["page_count"], "status": state["status"],
            "created_at": state["created_at"], "uploaded_by": state.get("uploaded_by", ""),
            "chunks_by_default_count": len(ch),
            "chunk_count": len(ch), "included_count": sum(1 for c in ch if c["included"]),
            "document_id": state.get("document_id"), "error": state.get("error", ""),
            "quality": state.get("quality", {}), "data_type": state.get("data_type", ""),
            "enriched_count": sum(1 for c in ch if (c.get("meta") or {}).get("llm_context")),
            "asset_count": len(state.get("assets") or []),
        }

    # ------------------------------------------------------------------ stage
    def stage(self, *, org: str, user: str, filename: str, blob: bytes, extractor: Any = None,
              progress: Optional[Callable[[int, str], None]] = None,
              sid: Optional[str] = None, keep_on_error: bool = False) -> Dict[str, Any]:
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED:
            raise StagingError(f"Unsupported file type '{suffix}'.")
        title = Path(filename).stem.replace("_", " ").replace("-", " ").strip().title() or filename
        sid = sid or f"st_{uuid.uuid4().hex[:12]}"
        d = self._dir(org, sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"raw{suffix}").write_bytes(blob)
        pages: List[Any] = []
        try:
            if suffix in TABULAR:
                markdown, chunks = chunk_tabular(blob, suffix, title=title)
                engine, page_count = "pandas", 1
            elif suffix == ".json":
                markdown, chunks = chunk_json(blob, title=title)
                engine, page_count = "json", 1
            elif suffix in sc.SQL_SUFFIXES:
                markdown, chunks = sc.chunk_sql(blob, suffix, title=title)
                engine, page_count = "schema", 1
            elif suffix in sc.EMAIL_SUFFIXES:
                markdown, chunks = sc.chunk_email(blob, suffix, title=title)
                engine, page_count = "email", 1
            elif suffix in sc.TRANSCRIPT_SUFFIXES or suffix in sc.AUDIO_SUFFIXES:
                if progress:
                    progress(15, "Transcribing")
                markdown, chunks = sc.chunk_transcript(blob, suffix, title=title)
                engine = "whisper" if suffix in sc.AUDIO_SUFFIXES else "transcript"
                page_count = 1
            else:
                if progress:
                    progress(15, "Extracting document (Marker for PDFs)")
                ex = extract_document(blob, suffix, filename, extractor)
                markdown, engine, page_count, pages = ex.markdown, ex.engine, ex.page_count, ex.pages
                chunks = chunk_pages(pages, title=title, markdown=markdown)
            if not chunks:
                raise StagingError("No extractable content found in this file.")
            quality = validate_chunks(chunks)
        except Exception as exc:
            if keep_on_error:
                err_state = {
                    "id": sid, "org": org, "uploaded_by": user, "file_name": filename, "suffix": suffix,
                    "title": title, "engine": "error", "page_count": 0, "status": "failed",
                    "error": str(exc), "quality": {}, "data_type": "", "created_at": time.time(),
                    "pages": [], "chunks": [], "assets": [],
                }
                with self._lock:
                    self._save(org, sid, err_state)
            else:
                shutil.rmtree(d, ignore_errors=True)
            raise
        (d / "document.md").write_text(markdown, encoding="utf-8")
        assets: List[Dict[str, Any]] = []
        if suffix == ".pdf":
            from Agents.RAG.Ingestion.pdf_assets import extract_pdf_images

            if progress:
                progress(65, "Extracting embedded PDF images into assets folder")
            assets = extract_pdf_images(blob, d / "assets")
        state = {
            "id": sid, "org": org, "uploaded_by": user, "file_name": filename, "suffix": suffix,
            "title": title, "engine": engine, "page_count": page_count, "status": "review",
            "quality": quality, "data_type": chunks[0].data_type if chunks else "",
            "created_at": time.time(), "pages": [
                {"page_number": p.page_number, "section_heading": p.section_heading, "text": p.text} for p in pages
            ],
            "chunks": [c.to_dict() for c in chunks],
            "assets": assets,
        }
        with self._lock:
            self._save(org, sid, state)
        return self._summary(state)

    def stage_async(self, *, org: str, user: str, filename: str, blob: bytes, extractor: Any = None) -> Dict[str, Any]:
        """Queue staging in a background thread and return the processing summary immediately."""
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED:
            raise StagingError(f"Unsupported file type '{suffix}'.")
        title = Path(filename).stem.replace("_", " ").replace("-", " ").strip().title() or filename
        sid = f"st_{uuid.uuid4().hex[:12]}"
        d = self._dir(org, sid)
        d.mkdir(parents=True, exist_ok=True)
        init_state = {
            "id": sid, "org": org, "uploaded_by": user, "file_name": filename, "suffix": suffix,
            "title": title, "engine": "marker+rag-parallel" if suffix == ".pdf" else "pending",
            "page_count": 0, "status": "processing", "error": "", "quality": {}, "data_type": "",
            "created_at": time.time(), "pages": [], "chunks": [], "assets": [],
        }
        with self._lock:
            self._save(org, sid, init_state)

        def _worker() -> None:
            try:
                self.stage(
                    org=org,
                    user=user,
                    filename=filename,
                    blob=blob,
                    extractor=extractor,
                    sid=sid,
                    keep_on_error=True,
                )
            except Exception:
                pass

        threading.Thread(target=_worker, name=f"kb-stage-{sid}", daemon=True).start()
        return self._summary(init_state)

    # ------------------------------------------------------------------ read
    def list(self, org: str) -> List[Dict[str, Any]]:
        base = self.root / re.sub(r"[^A-Za-z0-9_-]", "_", org or "none")
        out = []
        if base.is_dir():
            for p in base.glob("st_*/state.json"):
                try:
                    out.append(self._summary(json.loads(p.read_text(encoding="utf-8"))))
                except Exception:
                    continue
        return sorted(out, key=lambda s: -s["created_at"])

    def get(self, org: str, sid: str, *, with_markdown: bool = True) -> Dict[str, Any]:
        state = self._load(org, sid)
        body = {
            **self._summary(state),
            "title": state["title"],
            "chunks": state["chunks"],
            "assets": state.get("assets") or [],
        }
        if with_markdown:
            md = self._dir(org, sid) / "document.md"
            body["markdown"] = md.read_text(encoding="utf-8") if md.is_file() else ""
        return body

    def asset_path(self, org: str, sid: str, filename: str) -> Optional[Path]:
        from Agents.RAG.Ingestion.pdf_assets import safe_asset_file

        return safe_asset_file(self._dir(org, sid) / "assets", filename)

    def raw_path(self, org: str, sid: str) -> Optional[Path]:
        state = self._load(org, sid)
        p = self._dir(org, sid) / f"raw{state['suffix']}"
        return p if p.is_file() else None

    # ------------------------------------------------------------------ edit
    def _mutate(self, org: str, sid: str, fn: Callable[[Dict[str, Any]], Any]) -> Any:
        with self._lock:
            state = self._load(org, sid)
            if state["status"] not in ("review", "failed"):
                raise StagingError("This upload is already committed.")
            result = fn(state)
            self._save(org, sid, state)
            return result if result is not None else self._summary(state)

    def set_included(self, org: str, sid: str, ids: List[str], included: bool) -> Dict[str, Any]:
        want = set(ids)

        def fn(state: Dict[str, Any]) -> None:
            for c in state["chunks"]:
                if c["id"] in want:
                    c["included"] = included
                    c["exclude_reason"] = "" if included else "Excluded by reviewer"
        return self._mutate(org, sid, fn)

    def delete_chunks(self, org: str, sid: str, ids: List[str]) -> Dict[str, Any]:
        gone = set(ids)

        def fn(state: Dict[str, Any]) -> None:
            state["chunks"] = [c for c in state["chunks"] if c["id"] not in gone]
            for i, c in enumerate(state["chunks"], 1):
                c["index"] = i
        return self._mutate(org, sid, fn)

    def edit_chunk(self, org: str, sid: str, chunk_id: str, content: str) -> Dict[str, Any]:
        text = content.strip()
        if not text:
            raise StagingError("Chunk text cannot be empty.")

        def fn(state: Dict[str, Any]) -> None:
            for c in state["chunks"]:
                if c["id"] == chunk_id:
                    c["content"], c["token_count"] = text, max(1, len(text.split()))
                    c["start"] = c["end"] = None
                    return
            raise StagingError("Chunk not found.")
        return self._mutate(org, sid, fn)

    def exclude_by_prompt(self, org: str, sid: str, prompt: str) -> Dict[str, Any]:
        def fn(state: Dict[str, Any]) -> Dict[str, Any]:
            objs = [StagedChunk.from_dict(c) for c in state["chunks"]]
            res = apply_exclude_prompt(objs, prompt)
            state["chunks"] = [c.to_dict() for c in objs]
            return {**res, **self._summary(state)}
        return self._mutate(org, sid, fn)

    def enrich(self, org: str, sid: str, complete: Callable[[str], str]) -> Dict[str, Any]:
        """LLM contextual-retrieval prefixes, validated against the source text."""
        state = self._load(org, sid)
        objs = [StagedChunk.from_dict(c) for c in state["chunks"]]
        res = enrich_chunks(objs, complete, title=state["title"])

        def fn(st: Dict[str, Any]) -> Dict[str, Any]:
            by_id = {o.id: o for o in objs}
            for c in st["chunks"]:
                o = by_id.get(c["id"])
                if o is not None and o.meta.get("llm_context"):
                    c.setdefault("meta", {})["llm_context"] = o.meta["llm_context"]
            return {**res, **self._summary(st)}
        return self._mutate(org, sid, fn)

    def discard(self, org: str, sid: str) -> bool:
        d = self._dir(org, sid)
        if not d.is_dir():
            return False
        shutil.rmtree(d, ignore_errors=True)
        return True

    # ------------------------------------------------------------------ commit
    def commit(self, *, org: str, sid: str, ingest: Any, doc_type: str = "operational",
               tables: Any = None,
               data_engine: Any = None,
               title: Optional[str] = None,
               doc_key: Optional[str] = None,
               source_authority: Optional[str] = None,
               version: str = "1.0",
               product_tags: Optional[List[str]] = None,
               valid_from: Optional[str] = None,
               valid_to: Optional[str] = None,
               progress: Optional[Callable[[int, str], None]] = None) -> Dict[str, Any]:
        with self._lock:
            state = self._load(org, sid)
            if state["status"] == "committed":
                raise StagingError("Already committed.")
            chunks = [StagedChunk.from_dict(c) for c in state["chunks"] if c["included"]]
            if not chunks:
                raise StagingError("Select at least one chunk to index.")
            state["status"] = "indexing"
            self._save(org, sid, state)
        d = self._dir(org, sid)
        eff_title = (title or state["title"]).strip() or state["title"]
        eff_key = (doc_key or f"{org}-{Path(state['file_name']).stem}-{sid[3:9]}").strip()
        eff_auth = source_authority or ("ACMIIL_PRODUCT" if org == "__admin__" else f"ORG:{org}")
        try:
            from Agents.RAG.Domain.models import ParsedPage
            from Agents.RAG.Ingestion.pdf_assets import copy_assets_dir

            res = ingest.ingest_prepared(
                filename=state["file_name"],
                blob=(d / f"raw{state['suffix']}").read_bytes(),
                markdown=(d / "document.md").read_text(encoding="utf-8"),
                engine=state["engine"],
                page_count=state["page_count"],
                pages=[ParsedPage(**p) for p in state.get("pages", [])],
                chunks=chunks,
                doc_key=eff_key,
                title=eff_title,
                doc_type=doc_type,
                source_authority=eff_auth,
                version=version or "1.0",
                product_tags=product_tags,
                tenant_id="" if org == "__admin__" else org,
                valid_from=valid_from,
                valid_to=valid_to,
                progress_callback=progress,
            )
            if (d / "assets").is_dir() and hasattr(ingest, "doc_assets_dir"):
                copied = copy_assets_dir(d / "assets", ingest.doc_assets_dir(res["doc_id"]))
                res["assets_count"] = len(copied)
            if tables is not None and state["suffix"] in TABULAR:
                res["tables"] = tables.load_file(
                    org=org, document_id=res["doc_id"], title=eff_title,
                    blob=(d / f"raw{state['suffix']}").read_bytes(), suffix=state["suffix"],
                )
        except Exception as exc:
            with self._lock:
                state["status"], state["error"] = "failed", str(exc)[:500]
                self._save(org, sid, state)
            raise
        if data_engine is not None:
            # Structured path: the same reviewed upload also feeds the DataEngine (tables -> Parquet + catalog).
            # The text path above is already committed; a data-side problem must never undo it.
            try:
                tenant = "__admin__" if org == "__admin__" else org
                res["datasets"] = data_engine.ingest_committed(
                    tenant, document_id=res["doc_id"], title=eff_title, file_name=state["file_name"],
                    blob=(d / f"raw{state['suffix']}").read_bytes(), suffix=state["suffix"],
                    chunks=state["chunks"])
            except Exception as exc:
                res["datasets"] = {"status": "failed", "error": str(exc)[:300]}
        with self._lock:
            state["status"], state["document_id"] = "committed", res["doc_id"]
            # drafts of excluded chunks are no longer needed once indexed
            state["chunks"] = [c for c in state["chunks"] if c["included"]]
            self._save(org, sid, state)
        return {**res, "staging_id": sid}


def export_tables_xlsx(markdown: str) -> bytes:
    """All markdown tables in one formatted sheet (the Colab Marker notebook's Excel output)."""
    import pandas as pd
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from Agents.RAG.Ingestion.library import markdown_tables

    rows: List[Dict[str, Any]] = []
    for t in markdown_tables(markdown, max_tables=500, max_rows=100000):
        for r in t["rows"]:
            rows.append({"Table_No": t["index"] + 1, "Table_Title": t["title"], **r})
    if not rows:
        rows = [{"Extracted_Text": " ".join(markdown.split())[:30000]}]
    df = pd.DataFrame(rows).fillna("")
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, sheet_name="Extracted_Data", index=False)
        ws = w.sheets["Extracted_Data"]
        for cell in ws[1]:
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.font = Font(bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for i, col in enumerate(df.columns, 1):
            width = max(len(str(col)), *(len(str(v)) for v in df[col].head(200))) + 2
            ws.column_dimensions[get_column_letter(i)].width = min(max(width, 12), 60)
    return buf.getvalue()
