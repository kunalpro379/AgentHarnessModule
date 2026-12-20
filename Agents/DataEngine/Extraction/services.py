"""One extraction service per kind of file. Each reads its format natively; only PDFs/images go to Marker.

| service        | files                                   | how                                                  |
|----------------|-----------------------------------------|------------------------------------------------------|
| spreadsheet    | .csv .tsv .xlsx .xlsm .xls .xlsb         | cells -> table detection (RAG/Ingestion/spreadsheet)  |
| docx           | .docx                                   | python-docx: paragraphs as text, Word tables as tables|
| json           | .json                                   | arrays of objects -> tables, other values -> text     |
| text           | .md .txt                                | text; Markdown tables -> tables                       |
| marker-pdf     | .pdf .png .jpg .jpeg .tif .tiff .webp   | Marker OCR/layout -> Markdown (see marker_service)    |
"""
from __future__ import annotations

import io
import json
from typing import Any, Dict, List, Optional, Tuple

from Agents.DataEngine.Contracts.extraction import ExtractionResult, TableBlock, TextBlock
from Agents.RAG.Ingestion.spreadsheet import (SPREADSHEET_SUFFIXES, SheetTable, detect_tables,
                                                          read_workbook, unique_columns)

MAX_JSON_ROWS = 200_000


def _block(t: SheetTable, name: str) -> TableBlock:
    cols = unique_columns(t.columns)
    rows = [dict(zip(cols, r + [""] * (len(cols) - len(r)))) for r in t.rows]
    return TableBlock(rows=rows, title=t.title, sheet=t.sheet,
                      raw={"columns": cols, "name": name, "range": t.cell_range, "dropped_totals": t.dropped_totals})


def _names(tables: List[SheetTable], single_default: str = "") -> List[str]:
    """Dataset name hints: the sheet name, plus the table title or position when a sheet holds several."""
    per_sheet: Dict[str, int] = {}
    for t in tables:
        per_sheet[t.sheet] = per_sheet.get(t.sheet, 0) + 1
    seen: Dict[str, int] = {}
    out = []
    for t in tables:
        base = t.sheet if per_sheet[t.sheet] == 1 else f"{t.sheet}_{t.title or 'table'}"
        if len(tables) == 1 and single_default is not None and t.sheet in ("Data", ""):
            base = single_default
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(base if n == 0 else f"{base}_{n + 1}")
    return out


def _markdown(tables: List[SheetTable], max_rows: int = 50) -> str:
    parts = []
    for t in tables:
        cols = unique_columns(t.columns)
        lines = [f"## {t.label}", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        lines += ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in t.rows[:max_rows]]
        if len(t.rows) > max_rows:
            lines.append(f"\n_{len(t.rows) - max_rows} more rows_")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


class SpreadsheetService:
    name = "spreadsheet"
    suffixes = frozenset(SPREADSHEET_SUFFIXES)

    def extract(self, blob: bytes, suffix: str, filename: str) -> ExtractionResult:
        wb = read_workbook(blob, suffix)
        names = _names(wb.tables)
        tables = [_block(t, n) for t, n in zip(wb.tables, names)]
        notes = [TextBlock(text=text, heading=sheet) for sheet, text in wb.notes]
        return ExtractionResult(service=self.name, engine="spreadsheet", filename=filename,
                                markdown=_markdown(wb.tables), text_blocks=notes, tables=tables,
                                page_count=len(wb.sheets) or 1, confidence=1.0, warnings=list(wb.warnings))


class DocxService:
    name = "docx"
    suffixes = frozenset({".docx"})

    def extract(self, blob: bytes, suffix: str, filename: str) -> ExtractionResult:
        from docx import Document

        from Agents.RAG.Ingestion.document_extract import docx_to_markdown, sections_from_markdown

        from docx.table import Table
        from docx.text.paragraph import Paragraph

        md = docx_to_markdown(blob)
        doc = Document(io.BytesIO(blob))
        found: List[SheetTable] = []
        warnings: List[str] = []
        heading = ""                         # the nearest heading above a table names it ("Branch exposure")
        i = 0
        for child in doc.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                p = Paragraph(child, doc)
                style = (getattr(p.style, "name", "") or "").lower()
                if p.text.strip() and (style.startswith("heading") or style.startswith("title")):
                    heading = " ".join(p.text.split())[:80]
                continue
            if tag != "tbl":
                continue
            i += 1
            t = Table(child, doc)
            grid = [[" ".join(c.text.split()) for c in r.cells] for r in t.rows]
            tables, _ = detect_tables(grid, heading or f"table_{i}")
            heading = ""                     # a heading names only the first table under it
            found.extend(tables)
            dropped = sum(x.dropped_totals for x in tables)
            if dropped:
                warnings.append(f"Word table {i}: {dropped} total row(s) left out so sums are not counted twice")
        blocks = [TextBlock(text=p.text, page=1, heading=p.section_heading)
                  for p in sections_from_markdown(md, default_heading="Document")] if md else []
        names = _names(found)
        return ExtractionResult(service=self.name, engine="python-docx", filename=filename, markdown=md,
                                text_blocks=blocks, tables=[_block(t, n) for t, n in zip(found, names)],
                                confidence=1.0 if md else 0.0,
                                warnings=warnings + ([] if md else ["No text found in this Word document."]))


def _flat(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, default=str)[:2000]
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return str(v)


def _record_lists(node: Any, path: str, out: List[Tuple[str, List[dict]]], text: List[str], depth: int = 0) -> None:
    if depth > 4:
        return
    if isinstance(node, list):
        objs = [x for x in node if isinstance(x, dict)]
        if objs and len(objs) >= max(1, len(node) // 2):
            out.append((path or "records", objs))
        elif node:
            text.append(f"{path or 'value'}: " + ", ".join(_flat(x) for x in node[:100]))
    elif isinstance(node, dict):
        scalars = []
        for k, v in node.items():
            p = f"{path}.{k}" if path else str(k)
            if isinstance(v, (dict, list)):
                _record_lists(v, p, out, text, depth + 1)
            else:
                scalars.append(f"{k}: {_flat(v)}")
        if scalars:
            text.append((f"{path}\n" if path else "") + "\n".join(scalars))


class JsonService:
    name = "json"
    suffixes = frozenset({".json"})

    def extract(self, blob: bytes, suffix: str, filename: str) -> ExtractionResult:
        try:
            data = json.loads(blob.decode("utf-8-sig", errors="replace"))
        except ValueError as exc:
            # JSON Lines: one object per line
            try:
                data = [json.loads(line) for line in blob.decode("utf-8", errors="replace").splitlines() if line.strip()]
            except ValueError:
                raise ValueError(f"Not valid JSON: {exc}") from None
        lists: List[Tuple[str, List[dict]]] = []
        text: List[str] = []
        _record_lists(data, "", lists, text)
        tables: List[TableBlock] = []
        warnings: List[str] = []
        for path, objs in lists:
            if len(objs) > MAX_JSON_ROWS:
                warnings.append(f"{path}: only the first {MAX_JSON_ROWS:,} of {len(objs):,} records were read")
                objs = objs[:MAX_JSON_ROWS]
            cols: List[str] = []
            for o in objs:                                   # one level of nesting becomes parent.child columns
                for k, v in o.items():
                    keys = [f"{k}.{k2}" for k2 in v] if isinstance(v, dict) else [str(k)]
                    for key in keys:
                        if key not in cols:
                            cols.append(key)

            def get(o: dict, key: str) -> str:
                if key in o:
                    return _flat(o[key])
                a, _, b = key.partition(".")
                inner = o.get(a)
                return _flat(inner.get(b)) if isinstance(inner, dict) else ""
            rows = [{c: get(o, c) for c in cols} for o in objs]
            tables.append(TableBlock(rows=rows, title=path, raw={"columns": cols, "name": path.replace(".", "_")}))
        blocks = [TextBlock(text=t) for t in text if t.strip()]
        md = "\n\n".join(f"```\n{t}\n```" for t in text[:50])
        return ExtractionResult(service=self.name, engine="json", filename=filename, markdown=md, text_blocks=blocks,
                                tables=tables, confidence=1.0, warnings=warnings)


class TextService:
    name = "text"
    suffixes = frozenset({".md", ".txt"})

    def extract(self, blob: bytes, suffix: str, filename: str) -> ExtractionResult:
        from Agents.RAG.Ingestion.document_extract import sections_from_markdown
        from Agents.RAG.Ingestion.library import markdown_tables
        from Agents.RAG.Ingestion.parsers import parse_frontmatter

        _, body = parse_frontmatter(blob.decode("utf-8", errors="replace"))
        md = body.strip()
        tables = [TableBlock(rows=t["rows"], title=t["title"], raw={"columns": t["columns"], "name": t["title"]})
                  for t in markdown_tables(md)]
        blocks = [TextBlock(text=p.text, page=1, heading=p.section_heading)
                  for p in sections_from_markdown(md, default_heading="Document")]
        return ExtractionResult(service=self.name, engine="markdown", filename=filename, markdown=md,
                                text_blocks=blocks, tables=tables, confidence=1.0 if md else 0.0)


def build_registry(marker: Optional[Any] = None):
    """Registry with one service per file kind; Marker only sees PDFs and images."""
    from Agents.DataEngine.Extraction.marker_service import MarkerPdfService
    from Agents.DataEngine.Extraction.registry import ExtractorRegistry

    reg = ExtractorRegistry()
    for svc in (SpreadsheetService(), DocxService(), JsonService(), TextService()):
        reg.register(svc)
    reg.register(MarkerPdfService(marker), default=True)
    return reg
