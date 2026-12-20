"""PDF / image extraction with Marker (OCR + layout + tables -> Markdown).

Three ways to run it, chosen by ``rag.pdf_extractor`` in runtime.json (or the
``MARKER_MODE`` env var):

* ``remote`` - POST the file to a Marker server, e.g. the Colab notebook in
  Documentation/marker_colab.ipynb exposed through a tunnel. Set ``MARKER_API_URL``
  (and ``MARKER_API_KEY``) in .env.
* ``local``  - use the ``marker-pdf`` package installed in this Python environment
  (``pip install marker-pdf``; downloads several GB of models on first use).
* ``pypdf``  - no Marker; plain text layer only (no OCR, no tables).

``auto`` (default) tries remote, then local, then falls back to pypdf.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Hyperflow.RAG.Marker")

MARKER_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
# Marker's paginated output inserts lines like "{3}------------------------------------------------".
_PAGE_MARK = re.compile(r"^\{(\d+)\}-{8,}\s*$", re.M)


@dataclass
class ExtractionResult:
    markdown: str
    engine: str  # "marker-remote" | "marker-local"
    page_markdown: List[str] = field(default_factory=list)  # one entry per page when known
    metadata: Dict[str, Any] = field(default_factory=dict)


def split_pages(markdown: str) -> List[str]:
    """Split Marker paginated output into per-page markdown (page markers removed)."""
    parts = _PAGE_MARK.split(markdown)
    if len(parts) <= 1:
        return [markdown.strip()]
    # parts = [before, n1, text1, n2, text2, ...]
    pages = [p.strip() for p in parts[2::2]]
    lead = parts[0].strip()
    if lead and pages:
        pages[0] = f"{lead}\n\n{pages[0]}"
    return pages or [markdown.strip()]


class MarkerExtractor:
    _local_lock = threading.Lock()
    _local_models: Any = None
    _local_busy: bool = False

    def __init__(
        self,
        *,
        mode: str = "auto",
        api_url: str = "",
        api_key: str = "",
        timeout_s: float = 900.0,
        local_timeout_s: float = 25.0,
        force_ocr: bool = False,
    ) -> None:
        self.mode = (os.environ.get("MARKER_MODE") or mode or "auto").strip().lower()
        self.api_url = (os.environ.get("MARKER_API_URL") or api_url or "").strip().rstrip("/")
        self.api_key = (os.environ.get("MARKER_API_KEY") or api_key or "").strip()
        self.timeout_s = float(os.environ.get("MARKER_TIMEOUT_S") or timeout_s)
        self.local_timeout_s = float(os.environ.get("MARKER_LOCAL_TIMEOUT_S") or local_timeout_s)
        env_ocr = os.environ.get("MARKER_FORCE_OCR")
        self.force_ocr = (env_ocr.strip().lower() in {"1", "true", "yes"}) if env_ocr else bool(force_ocr)

    # ------------------------------------------------------------------ status
    @staticmethod
    def local_installed() -> bool:
        import importlib.util

        return importlib.util.find_spec("marker") is not None

    def engines(self) -> List[str]:
        """Engines to try, in order, for the configured mode."""
        if self.mode in ("pypdf", "off", "none"):
            return []
        order: List[str] = []
        if self.mode in ("auto", "remote") and self.api_url:
            order.append("remote")
        if self.mode in ("auto", "local") and self.local_installed():
            order.append("local")
        return order

    def status(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "remote_configured": bool(self.api_url),
            "local_installed": self.local_installed(),
            "active_engines": self.engines(),
            "force_ocr": self.force_ocr,
        }

    # -------------------------------------------------------------- extraction
    def extract(self, blob: bytes, filename: str) -> Optional[ExtractionResult]:
        """Return Marker markdown, or None if no Marker engine is available/succeeds."""
        last_err: Optional[Exception] = None
        for engine in self.engines():
            try:
                res = self._remote(blob, filename) if engine == "remote" else self._local(blob, filename)
                if res.markdown.strip():
                    return res
            except Exception as exc:  # try the next engine, then fall back
                last_err = exc
                logger.warning("Marker %s extraction failed for %s: %s", engine, filename, exc)
        if last_err is not None:
            logger.warning("All Marker engines failed for %s; falling back.", filename)
        return None

    def _remote(self, blob: bytes, filename: str) -> ExtractionResult:
        import httpx

        headers = {"X-API-Key": self.api_key} if self.api_key else {}
        with httpx.Client(timeout=self.timeout_s, follow_redirects=True) as client:
            r = client.post(
                f"{self.api_url}/convert",
                files={"file": (Path(filename).name, blob, "application/octet-stream")},
                data={"force_ocr": "true" if self.force_ocr else "false", "paginate": "true"},
                headers=headers,
            )
        r.raise_for_status()
        body = r.json()
        md = str(body.get("markdown") or "")
        pages = body.get("pages") or split_pages(md)
        clean = _PAGE_MARK.sub("", md).strip()
        return ExtractionResult(markdown=clean, engine="marker-remote", page_markdown=[str(p) for p in pages], metadata=body.get("metadata") or {})

    def _local(self, blob: bytes, filename: str) -> ExtractionResult:
        with self._local_lock:
            if MarkerExtractor._local_busy:
                raise TimeoutError(f"Marker local worker is busy with an earlier job; skipping {filename}.")
            MarkerExtractor._local_busy = True

        done = threading.Event()
        outcome: Dict[str, Any] = {}

        def runner() -> None:
            try:
                outcome["result"] = self._local_sync(blob, filename)
            except BaseException as exc:  # propagate worker failure to caller
                outcome["error"] = exc
            finally:
                done.set()

        t = threading.Thread(target=runner, name="marker-local", daemon=True)
        t.start()
        if not done.wait(timeout=self.local_timeout_s):
            raise TimeoutError(
                f"Marker local extraction timed out after {self.local_timeout_s:.0f}s for {filename}."
            )
        if "error" in outcome:
            raise outcome["error"]
        return outcome["result"]

    def _local_sync(self, blob: bytes, filename: str) -> ExtractionResult:
        try:
            from marker.config.parser import ConfigParser
            from marker.converters.pdf import PdfConverter
            from marker.models import create_model_dict
            from marker.output import text_from_rendered

            if MarkerExtractor._local_models is None:
                logger.info("Loading Marker models (first run downloads them)...")
                MarkerExtractor._local_models = create_model_dict()
            models = MarkerExtractor._local_models
            cfg = ConfigParser({
                "output_format": "markdown",
                "force_ocr": self.force_ocr,
                "paginate_output": True,
                "disable_multiprocessing": True,
            })
            converter = PdfConverter(
                config=cfg.generate_config_dict(),
                artifact_dict=models,
                processor_list=cfg.get_processors(),
                renderer=cfg.get_renderer(),
            )
            suffix = Path(filename).suffix.lower() or ".pdf"
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"input{suffix}"
                path.write_bytes(blob)
                rendered = converter(str(path))
            md, _, _images = text_from_rendered(rendered)
            pages = split_pages(md)
            return ExtractionResult(
                markdown=_PAGE_MARK.sub("", md).strip(),
                engine="marker-local",
                page_markdown=pages,
                metadata=getattr(rendered, "metadata", {}) or {},
            )
        finally:
            with self._local_lock:
                MarkerExtractor._local_busy = False
