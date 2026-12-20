"""Parallel Marker-PDF page-by-page extraction + concurrent RAG indexing pipeline.

Marker extracts one page (or small page batch) at a time and pushes each
extracted page onto a queue; a concurrent RAG worker thread chunks and indexes
that page immediately while Marker extracts the next page.
"""
from __future__ import annotations

import io
import logging
import queue
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from Agents.RAG.Domain.models import ParsedPage
from Agents.RAG.Ingestion.document_extract import sections_from_markdown
from Agents.RAG.Ingestion.marker_extractor import MarkerExtractor
from Agents.RAG.Ingestion.parsers import PdfParser

logger = logging.getLogger("Hyperflow.RAG.Parallel")


@dataclass
class RagPipelineTask:
    task_id: str
    filename: str
    status: str = "running"  # running | completed | failed
    stage: str = "initializing"  # marker_extracting | rag_indexing | completed | failed
    total_pages: int = 0
    extracted_pages: int = 0
    indexed_pages: int = 0
    chunks_indexed: int = 0
    engine: str = "auto"
    error: str = ""
    started_at: float = field(default_factory=time.time)
    ended_at: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        now = self.ended_at or time.time()
        d["elapsed_ms"] = round((now - self.started_at) * 1000, 1)
        return d


class RagBackgroundRegistry:
    """In-process registry of recent parallel Marker + RAG background tasks."""

    def __init__(self, max_tasks: int = 40) -> None:
        self._lock = threading.Lock()
        self._tasks: Dict[str, RagPipelineTask] = {}
        self._order: List[str] = []
        self._max = max_tasks

    def create(self, filename: str, total_pages: int = 0, engine: str = "auto") -> RagPipelineTask:
        tid = f"rag_{uuid.uuid4().hex[:10]}"
        task = RagPipelineTask(task_id=tid, filename=filename, total_pages=total_pages, engine=engine)
        with self._lock:
            self._tasks[tid] = task
            self._order.append(tid)
            while len(self._order) > self._max:
                old = self._order.pop(0)
                self._tasks.pop(old, None)
        return task

    def update(self, task_id: str, **patch: Any) -> None:
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                return
            for k, v in patch.items():
                if hasattr(t, k):
                    setattr(t, k, v)

    def list_tasks(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [self._tasks[tid].to_dict() for tid in reversed(self._order) if tid in self._tasks]


_REGISTRY = RagBackgroundRegistry()


def get_rag_task_registry() -> RagBackgroundRegistry:
    return _REGISTRY


def _split_pdf_single_pages(blob: bytes) -> List[bytes]:
    """Split a PDF into single-page PDF byte blobs using pypdf."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(blob))
    pages: List[bytes] = []
    for page in reader.pages:
        writer = PdfWriter()
        writer.add_page(page)
        buf = io.BytesIO()
        writer.write(buf)
        pages.append(buf.getvalue())
    return pages


def _extract_single_page(
    page_blob: bytes,
    page_idx: int,
    filename: str,
    marker: Optional[MarkerExtractor],
) -> tuple[List[ParsedPage], str, str]:
    """Extract one PDF page via Marker (if available) with fast pypdf fallback."""
    if marker is not None and marker.engines():
        res = marker.extract(page_blob, f"{filename}#p{page_idx}")
        if res is not None and res.markdown.strip():
            parsed = sections_from_markdown(
                res.markdown,
                page_number=page_idx,
                default_heading=f"Page {page_idx}",
            )
            if parsed:
                return parsed, res.markdown.strip(), res.engine
    # Fast pypdf fallback for this single page
    parsed = PdfParser().parse(page_blob)
    fixed = [ParsedPage(page_idx, p.section_heading, p.text) for p in parsed]
    md = "\n\n".join(p.text for p in fixed).strip()
    return fixed, md, "pypdf"


def run_parallel_pdf_rag_pipeline(
    *,
    blob: bytes,
    filename: str,
    marker: Optional[MarkerExtractor],
    on_page_extracted: Optional[Callable[[int, List[ParsedPage], str, str], int]] = None,
) -> Dict[str, Any]:
    """Run Marker page-by-page extraction and RAG indexing concurrently.

    ``on_page_extracted(page_idx, parsed_pages, page_markdown, engine)`` is invoked
    on a parallel consumer thread as soon as each page is extracted, and returns
    the number of chunks indexed for that page.
    """
    try:
        single_pages = _split_pdf_single_pages(blob)
    except Exception:
        single_pages = [blob]

    total = len(single_pages)
    task = _REGISTRY.create(filename=filename, total_pages=total, engine="marker+rag-parallel")
    _REGISTRY.update(task.task_id, stage="marker_extracting")

    page_q: "queue.Queue[Optional[tuple[int, List[ParsedPage], str, str]]]" = queue.Queue()
    all_pages: List[ParsedPage] = []
    md_parts: List[str] = []
    engines_used: List[str] = []
    total_chunks = 0
    errors: List[str] = []

    def rag_consumer() -> None:
        nonlocal total_chunks
        while True:
            item = page_q.get()
            if item is None:
                page_q.task_done()
                break
            p_idx, p_pages, p_md, p_eng = item
            try:
                if on_page_extracted is not None and p_pages:
                    added = int(on_page_extracted(p_idx, p_pages, p_md, p_eng) or 0)
                    total_chunks += added
                _REGISTRY.update(
                    task.task_id,
                    indexed_pages=task.indexed_pages + 1,
                    chunks_indexed=total_chunks,
                    stage="rag_indexing",
                )
            except Exception as exc:
                logger.warning("RAG parallel consumer failed on %s page %d: %s", filename, p_idx, exc)
                errors.append(f"page {p_idx}: {exc}")
            finally:
                page_q.task_done()

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="rag-indexer") as pool:
        consumer_fut = pool.submit(rag_consumer)
        for idx, page_blob in enumerate(single_pages, start=1):
            try:
                p_pages, p_md, p_eng = _extract_single_page(page_blob, idx, filename, marker)
            except Exception as exc:
                logger.warning("Page %d extraction failed for %s: %s", idx, filename, exc)
                p_pages, p_md, p_eng = [], "", "error"
            if p_pages:
                all_pages.extend(p_pages)
            if p_md:
                md_parts.append(f"## Page {idx}\n\n{p_md}" if not p_md.lstrip().startswith("#") else p_md)
            if p_eng not in ("error",) and p_eng not in engines_used:
                engines_used.append(p_eng)
            _REGISTRY.update(task.task_id, extracted_pages=idx, engine="+".join(engines_used) or "pypdf")
            page_q.put((idx, p_pages, p_md, p_eng))

        page_q.put(None)
        consumer_fut.result()

    status = "completed" if not errors else "partial"
    _REGISTRY.update(
        task.task_id,
        status=status,
        stage="completed",
        ended_at=time.time(),
        error="; ".join(errors[:3]),
    )
    return {
        "task_id": task.task_id,
        "pages": all_pages,
        "markdown": "\n\n".join(md_parts).strip(),
        "engine": "+".join(engines_used) or "pypdf",
        "page_count": total,
        "chunks_indexed": total_chunks,
    }
