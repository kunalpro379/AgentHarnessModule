"""marker-pdf service: wraps the existing RAG MarkerExtractor/extract_document path."""
from __future__ import annotations

from typing import Optional

from Agents.DataEngine.Contracts.extraction import ExtractionResult, TableBlock, TextBlock
from Agents.RAG.Ingestion.marker_extractor import MARKER_SUFFIXES, MarkerExtractor

class MarkerPdfService:
    """PDFs and images only. Spreadsheets, Word, JSON and text have their own native services (services.py)."""
    name = "marker-pdf"
    suffixes = frozenset(MARKER_SUFFIXES)

    def __init__(self, marker: Optional[MarkerExtractor] = None) -> None:
        self._marker = marker

    def extract(self, blob: bytes, suffix: str, filename: str) -> ExtractionResult:
        from Agents.RAG.Ingestion.document_extract import extract_document
        from Agents.RAG.Ingestion.library import markdown_tables

        marker = self._marker or MarkerExtractor(mode="auto")
        doc = extract_document(blob, suffix, filename, marker)
        md = doc.markdown or ""
        warnings = []
        confidence = 1.0
        if suffix in MARKER_SUFFIXES and not doc.engine.startswith("marker"):
            confidence = 0.6
            warnings.append(f"Marker unavailable; used '{doc.engine}' (no OCR or layout tables).")
        if not md.strip():
            confidence = 0.0
            warnings.append("No text extracted.")
        tables = [
            TableBlock(rows=t.get("rows", []) if isinstance(t, dict) else [], title=str(t.get("title", "")) if isinstance(t, dict) else "", raw=t if isinstance(t, dict) else {})
            for t in markdown_tables(md)
        ]
        blocks = [TextBlock(text=p.text, page=p.page_number, heading=p.section_heading) for p in doc.pages]
        return ExtractionResult(
            service=self.name, engine=doc.engine, filename=filename, markdown=md,
            text_blocks=blocks, tables=tables, page_count=doc.page_count,
            confidence=confidence, warnings=warnings,
        )
