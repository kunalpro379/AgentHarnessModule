"""One entry point for turning an uploaded file into (pages for RAG, rendered Markdown).

The Markdown is what users see in the document viewer and what the agent reads with
``read_document``; the pages are what gets chunked and indexed.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import List, Optional

from Agents.RAG.Domain.models import ParsedPage
from Agents.RAG.Ingestion.marker_extractor import MARKER_SUFFIXES, MarkerExtractor
from Agents.RAG.Ingestion.parsers import CsvExcelParser, MarkdownParser, PdfParser, parse_frontmatter
from Agents.RAG.Ingestion.spreadsheet import SPREADSHEET_SUFFIXES

_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")


@dataclass
class ExtractedDocument:
    pages: List[ParsedPage]
    markdown: str
    engine: str
    page_count: int


def sections_from_markdown(md: str, page_number: int = 1, default_heading: str = "Overview") -> List[ParsedPage]:
    """Split markdown into heading sections, keeping tables and lists intact."""
    out: List[ParsedPage] = []
    heading = default_heading
    buf: List[str] = []

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            out.append(ParsedPage(page_number, heading, text))

    for line in md.splitlines():
        m = _HEADING.match(line.strip())
        if m:
            flush()
            buf = []
            heading = re.sub(r"[*_`]", "", m.group(2)).strip()[:200] or heading
        else:
            buf.append(line)
    flush()
    return out


def _md_escape(cell: str) -> str:
    return " ".join(str(cell).split()).replace("|", "\\|")


def table_to_markdown(rows: List[List[str]]) -> str:
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [list(r) + [""] * (width - len(r)) for r in rows]
    head, body = rows[0], rows[1:]
    lines = ["| " + " | ".join(_md_escape(c) or " " for c in head) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(_md_escape(c) for c in r) + " |" for r in body]
    return "\n".join(lines)


def docx_to_markdown(blob: bytes) -> str:
    """Paragraphs, headings, lists and tables, in document order."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(blob))
    parts: List[str] = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, doc)
            text = p.text.strip()
            if not text:
                continue
            style = (getattr(p.style, "name", "") or "").lower()
            if style.startswith("heading"):
                level = re.findall(r"\d", style)
                parts.append("#" * min(4, int(level[0]) if level else 2) + " " + text)
            elif style.startswith("title"):
                parts.append("# " + text)
            elif "list" in style:
                parts.append(("1. " if "number" in style else "- ") + text)
            else:
                parts.append(text)
        elif tag == "tbl":
            t = Table(child, doc)
            rows = [[c.text for c in r.cells] for r in t.rows]
            md = table_to_markdown(rows)
            if md:
                parts.append(md)
    return "\n\n".join(parts).strip()


def extract_document(blob: bytes, suffix: str, filename: str, marker: Optional[MarkerExtractor]) -> ExtractedDocument:
    suffix = suffix.lower()

    if suffix in (".md", ".txt"):
        text = blob.decode("utf-8", errors="replace")
        _, body = parse_frontmatter(text)
        pages = MarkdownParser().parse(blob)
        return ExtractedDocument(pages=pages, markdown=body.strip(), engine="markdown", page_count=1)

    if suffix in MARKER_SUFFIXES:
        if suffix == ".pdf":
            from Agents.RAG.Ingestion.background_rag import run_parallel_pdf_rag_pipeline

            pipe_res = run_parallel_pdf_rag_pipeline(
                blob=blob,
                filename=filename,
                marker=marker,
            )
            if pipe_res["pages"]:
                return ExtractedDocument(
                    pages=pipe_res["pages"],
                    markdown=pipe_res["markdown"],
                    engine=pipe_res["engine"],
                    page_count=pipe_res["page_count"] or 1,
                )
        res = marker.extract(blob, filename) if marker is not None else None
        if res is not None:
            pages: List[ParsedPage] = []
            for i, page_md in enumerate(res.page_markdown or [res.markdown], start=1):
                pages.extend(sections_from_markdown(page_md, page_number=i, default_heading=f"Page {i}"))
            if not pages:
                raise ValueError("Marker returned no text for this document.")
            return ExtractedDocument(pages=pages, markdown=res.markdown, engine=res.engine, page_count=len(res.page_markdown) or 1)
        if suffix != ".pdf":
            raise ValueError(
                "Image files need OCR. Configure Marker (MARKER_API_URL to the Colab server, or pip install marker-pdf)."
            )
        try:
            pages = PdfParser().parse(blob)
        except ValueError as exc:
            if "No extractable text" in str(exc):
                raise ValueError(
                    "This PDF has no text layer (it is probably scanned). Enable Marker OCR: run the Colab notebook "
                    "in Documentation/marker_colab.ipynb and set MARKER_API_URL, or pip install marker-pdf."
                ) from exc
            raise
        md = "\n\n".join(f"## Page {p.page_number}\n\n{p.text}" for p in pages)
        return ExtractedDocument(pages=pages, markdown=md, engine="pypdf", page_count=len(pages))

    if suffix == ".docx":
        md = docx_to_markdown(blob)
        if not md:
            raise ValueError("No extractable text found in DOCX")
        pages = sections_from_markdown(md, default_heading="Document")
        return ExtractedDocument(pages=pages, markdown=md, engine="python-docx", page_count=1)

    if suffix in SPREADSHEET_SUFFIXES:             # cells are read directly; spreadsheets never go to Marker
        pages = CsvExcelParser().parse(blob, suffix)
        md = "\n\n".join(f"## {p.section_heading}\n\n{p.text}" for p in pages)
        return ExtractedDocument(pages=pages, markdown=md, engine="spreadsheet", page_count=len(pages))

    raise ValueError(f"Unsupported file type: {suffix}")
