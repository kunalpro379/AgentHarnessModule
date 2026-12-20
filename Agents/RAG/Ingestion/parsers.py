"""Strategy-pattern document parsers for MD/TXT, PDF, and DOCX."""
from __future__ import annotations

import io
import json
import re
from typing import Any, Dict, List, Tuple

from Agents.RAG.Domain.models import ParsedPage
from Agents.RAG.Domain.protocols import DocumentParser

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")


def parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    meta: Dict[str, Any] = {}
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            raw_fm = text[3:end].strip()
            body = text[end + 4 :].lstrip("\r\n")
            for line in raw_fm.splitlines():
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                key = k.strip()
                val = v.strip()
                if val.startswith("[") and val.endswith("]"):
                    try:
                        meta[key] = json.loads(val)
                        continue
                    except Exception:
                        pass
                meta[key] = val.strip('"\'')
    return meta, body


class MarkdownParser:
    def supports(self, suffix: str) -> bool:
        return suffix.lower() in {".md", ".txt"}

    def parse(self, blob: bytes) -> List[ParsedPage]:
        raw_text = blob.decode("utf-8")
        _, body = parse_frontmatter(raw_text)
        sections: List[ParsedPage] = []
        cur_heading = "Overview"
        buf: List[str] = []
        for line in body.splitlines():
            m = _HEADING_RE.match(line.strip())
            if m:
                if buf:
                    joined = "\n".join(buf).strip()
                    if joined:
                        sections.append(ParsedPage(1, cur_heading, joined))
                    buf = []
                cur_heading = m.group(2).strip()
            else:
                buf.append(line)
        if buf:
            joined = "\n".join(buf).strip()
            if joined:
                sections.append(ParsedPage(1, cur_heading, joined))
        if not sections:
            raise ValueError("Markdown/Text document contains no extractable text")
        return sections


class PdfParser:
    def supports(self, suffix: str) -> bool:
        return suffix.lower() == ".pdf"

    def parse(self, blob: bytes) -> List[ParsedPage]:
        if not blob.startswith(b"%PDF"):
            raise ValueError("Invalid PDF header (missing %PDF magic bytes)")
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(blob))
        pages: List[ParsedPage] = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append(ParsedPage(page_number=idx, section_heading=f"Page {idx}", text=txt))
        if not pages:
            raise ValueError("No extractable text found in PDF")
        return pages


class DocxParser:
    def supports(self, suffix: str) -> bool:
        return suffix.lower() == ".docx"

    def parse(self, blob: bytes) -> List[ParsedPage]:
        from docx import Document

        doc = Document(io.BytesIO(blob))
        sections: List[ParsedPage] = []
        cur_heading = "Document"
        buf: List[str] = []
        for para in doc.paragraphs:
            t = para.text.strip()
            if not t:
                continue
            style = getattr(para.style, "name", "") or ""
            if style.lower().startswith("heading"):
                if buf:
                    sections.append(ParsedPage(1, cur_heading, "\n".join(buf)))
                    buf = []
                cur_heading = t
            else:
                buf.append(t)
        if buf:
            sections.append(ParsedPage(1, cur_heading, "\n".join(buf)))
        if not sections:
            raise ValueError("No extractable text found in DOCX")
        return sections


class CsvExcelParser:
    """Spreadsheets -> one Markdown section per detected table (shared cell reader, never rendered)."""

    def supports(self, suffix: str) -> bool:
        from Agents.RAG.Ingestion.spreadsheet import SPREADSHEET_SUFFIXES

        return suffix.lower() in SPREADSHEET_SUFFIXES

    def parse(self, blob: bytes, suffix: str = "") -> List[ParsedPage]:
        import pandas as pd

        from Agents.RAG.Ingestion.spreadsheet import read_workbook, unique_columns

        if not suffix:     # callers that predate the suffix argument: sniff Excel containers, else CSV
            suffix = ".xls" if blob[:4] == b"\xd0\xcf\x11\xe0" else ".xlsx" if blob[:2] == b"PK" else ".csv"
        wb = read_workbook(blob, suffix)
        pages: List[ParsedPage] = []
        for idx, t in enumerate(wb.tables, start=1):
            cols = unique_columns(t.columns)
            df = pd.DataFrame([r + [""] * (len(cols) - len(r)) for r in t.rows], columns=cols)
            summary = [f"Sheet: {t.label} | Rows: {len(df)} | Columns: {', '.join(cols)}"]
            for c in cols[:12]:
                nums = pd.to_numeric(df[c].astype(str).str.replace(",", "", regex=False), errors="coerce")
                if len(df) and nums.notna().mean() >= 0.8:
                    summary.append(f"- {c}: sum={round(float(nums.sum()), 2)}, avg={round(float(nums.mean()), 2)}, "
                                   f"min={round(float(nums.min()), 2)}, max={round(float(nums.max()), 2)}")
            if t.dropped_totals:
                summary.append(f"({t.dropped_totals} total row(s) in the sheet are not repeated here)")
            text = "\n".join(summary)
            if len(df):
                text += "\n\n" + df.head(80).to_markdown(index=False)
            pages.append(ParsedPage(page_number=idx, section_heading=f"Sheet {t.label}", text=text))
        for sh, note in wb.notes:
            pages.append(ParsedPage(page_number=len(pages) + 1, section_heading=f"Sheet {sh} notes", text=note))
        return pages


class ParserRegistry:
    """Dispatches document bytes to the matching parser strategy."""

    def __init__(self, parsers: List[DocumentParser] | None = None) -> None:
        self.parsers: List[DocumentParser] = parsers or [
            MarkdownParser(),
            PdfParser(),
            DocxParser(),
            CsvExcelParser(),
        ]

    def parse(self, blob: bytes, suffix: str) -> List[ParsedPage]:
        for parser in self.parsers:
            if parser.supports(suffix):
                return parser.parse(blob)
        raise ValueError(f"Unsupported document extension: {suffix}")
