"""Spreadsheet reader: the one place CSV / TSV / XLSX / XLSM / XLS / XLSB files become tables.

Spreadsheets are read cell by cell (openpyxl, xlrd, pyxlsb, csv), never rendered. Real workbooks rarely start
with a clean header in row 1, so each sheet is turned into a grid and split into tables:

* merged cells are filled with their value (merged headers and merged category cells)
* blank rows split a sheet into blocks; 2+ blank columns split side-by-side tables (one blank column is a spacer)
* leading rows with a single filled cell are the table's title, not data
* the header is the first remaining row; a two-row header (merged group row + sub-headers) is joined
* a first row of numbers or dates means the table has no header (columns are named later)
* "Total" / "Subtotal" / "Grand total" rows are dropped so sums are not counted twice (reported in warnings)
* formula cells are read as their saved values; formulas without a saved value are reported
* dates become ISO strings, so later type inference never has to guess the format

Used by the DataEngine (Parquet), RAG staging chunks, the RAG parser and the evidence table store, so every
path sees the same tables.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, List, Optional, Sequence, Tuple

SPREADSHEET_SUFFIXES = {".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".xlsb"}
MAX_CELLS = 10_000_000             # per workbook; beyond this the rest is skipped with a warning
READ_ONLY_BYTES = 15 * 1024 * 1024  # larger xlsx files are streamed (merged cells are then not filled)

_TOTAL = re.compile(r"^\s*(grand\s+|sub\s*-?\s*)?totals?\b|^\s*sum\b|^\s*overall\s+total\b", re.I)
_NUM = re.compile(r"^\(?-?[₹$€£]?\s*-?\d[\d,]*(\.\d+)?\s*%?\)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?$")


@dataclass
class SheetTable:
    sheet: str
    title: str
    columns: List[str]
    rows: List[List[str]]
    cell_range: str = ""
    dropped_totals: int = 0

    @property
    def label(self) -> str:
        return f"{self.sheet} · {self.title}" if self.title else self.sheet


@dataclass
class Workbook:
    tables: List[SheetTable] = field(default_factory=list)
    notes: List[Tuple[str, str]] = field(default_factory=list)    # (sheet, text) outside any table
    warnings: List[str] = field(default_factory=list)
    sheets: List[str] = field(default_factory=list)


# ------------------------------------------------------------------ cell values
def cell_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, _dt.datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second) == (0, 0, 0) else v.isoformat(sep=" ")
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, _dt.time):
        return v.isoformat()
    if isinstance(v, float):
        if v != v:          # NaN
            return ""
        return str(int(v)) if v.is_integer() and abs(v) < 2**53 else repr(v)
    return " ".join(str(v).split())


def _is_num(s: str) -> bool:
    return bool(s) and bool(_NUM.match(s.replace(" ", "")))


def _is_value(s: str) -> bool:
    """A number or an ISO date: what data cells look like and header cells usually do not."""
    return _is_num(s) or bool(_DATE.match(s))


def _col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def sniff_delimiter(blob: bytes, suffix: str) -> str:
    """, ; | or tab; single-column files (no delimiter at all) fall back to a comma."""
    if suffix == ".tsv":
        return "\t"
    sample = blob[:16384].decode("utf-8", errors="replace")
    lines = [l for l in sample.splitlines()[:60] if l.strip()]
    # The delimiter that splits the most lines into the same number of fields wins; title lines above the
    # table (one field) do not confuse it the way they confuse csv.Sniffer.
    best, best_score = "", 0
    for d in (",", ";", "\t", "|"):
        counts = [l.count(d) for l in lines if l.count(d)]
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        score = counts.count(mode)
        if score > best_score:
            best, best_score = d, score
    if best:
        return best
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;|\t").delimiter
    except csv.Error:
        return ","


def _decode(blob: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return blob.decode(enc)
        except UnicodeDecodeError:
            continue
    return blob.decode("latin-1")


def _fill_merges(grid: List[List[str]], ranges: Iterable[Tuple[int, int, int, int]]) -> None:
    """Fill merged areas (0-based inclusive r0, c0, r1, c1) with their top-left value.

    A one-row merge with nothing else in its row is a title banner: it is left as a single cell so it stays a
    title instead of turning into a header row.
    """
    for r0, c0, r1, c1 in ranges:
        if r0 >= len(grid):
            continue
        v = grid[r0][c0] if c0 < len(grid[r0]) else ""
        if not v:
            continue
        if r0 == r1 and not any(x for j, x in enumerate(grid[r0]) if j < c0 or j > c1):
            continue
        for r in range(r0, min(r1, len(grid) - 1) + 1):
            row = grid[r]
            if len(row) <= c1:
                row.extend([""] * (c1 + 1 - len(row)))
            for c in range(c0, c1 + 1):
                row[c] = v


# ------------------------------------------------------------------ grids per format
def _grids_csv(blob: bytes, suffix: str) -> Iterable[Tuple[str, List[List[str]]]]:
    reader = csv.reader(io.StringIO(_decode(blob)), delimiter=sniff_delimiter(blob, suffix))
    yield "Data", [[" ".join(c.split()) for c in row] for row in reader]


def _grids_xlsx(blob: bytes, wb_out: Workbook) -> Iterable[Tuple[str, List[List[str]]]]:
    import openpyxl

    big = len(blob) > READ_ONLY_BYTES
    wb = openpyxl.load_workbook(io.BytesIO(blob), data_only=True, read_only=big)
    formulas: Optional[Any] = None
    if not big:
        try:
            formulas = openpyxl.load_workbook(io.BytesIO(blob), data_only=False, read_only=True)
        except Exception:
            formulas = None
    else:
        wb_out.warnings.append("large workbook: read in streaming mode, merged cells were not filled")
    budget = MAX_CELLS
    for ws in wb.worksheets:
        state = getattr(ws, "sheet_state", "visible")
        if state == "veryHidden":
            continue
        if state == "hidden":
            wb_out.warnings.append(f"sheet '{ws.title}' is hidden; it was read anyway")
        grid: List[List[str]] = []
        for row in ws.iter_rows(values_only=True):
            grid.append([cell_text(v) for v in row])
            budget -= len(row)
            if budget <= 0:
                wb_out.warnings.append(f"workbook has more than {MAX_CELLS:,} cells; the rest was not read")
                break
        if not big:
            _fill_merges(grid, [(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1)
                                for m in ws.merged_cells.ranges])
        if formulas is not None:
            missing = 0
            try:
                for r, row in enumerate(formulas[ws.title].iter_rows(values_only=True)):
                    for c, v in enumerate(row):
                        if isinstance(v, str) and v.startswith("=") and (r >= len(grid) or c >= len(grid[r])
                                                                          or not grid[r][c]):
                            missing += 1
            except Exception:
                missing = 0
            if missing:
                wb_out.warnings.append(f"sheet '{ws.title}': {missing} formula cell(s) have no saved value and read "
                                       "as empty (open and save the file in Excel to store results)")
        yield ws.title, grid
        if budget <= 0:
            break


def _grids_xls(blob: bytes, wb_out: Workbook) -> Iterable[Tuple[str, List[List[str]]]]:
    import xlrd

    book = xlrd.open_workbook(file_contents=blob, formatting_info=True)
    for sh in book.sheets():
        if getattr(sh, "visibility", 0) == 2:
            continue
        grid: List[List[str]] = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(cell_text(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)))
                    except Exception:
                        row.append(cell_text(cell.value))
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    row.append(cell_text(bool(cell.value)))
                elif cell.ctype in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append("")
                else:
                    row.append(cell_text(cell.value))
            grid.append(row)
        # xlrd ranges are half-open (rlo, rhi, clo, chi)
        _fill_merges(grid, [(r0, c0, r1 - 1, c1 - 1) for r0, r1, c0, c1 in getattr(sh, "merged_cells", [])])
        yield sh.name, grid


def _grids_xlsb(blob: bytes, wb_out: Workbook) -> Iterable[Tuple[str, List[List[str]]]]:
    from pyxlsb import open_workbook

    with open_workbook(io.BytesIO(blob)) as wb:
        for name in wb.sheets:
            with wb.get_sheet(name) as sh:
                yield name, [[cell_text(c.v) for c in row] for row in sh.rows()]


# ------------------------------------------------------------------ table detection
def _trim(grid: List[List[str]]) -> List[List[str]]:
    width = max((max((i + 1 for i, v in enumerate(r) if v), default=0) for r in grid), default=0)
    return [r[:width] + [""] * (width - len(r)) for r in grid]


def _blocks(grid: List[List[str]]) -> List[Tuple[int, List[List[str]]]]:
    """Runs of non-empty rows -> (first row index, rows)."""
    out: List[Tuple[int, List[List[str]]]] = []
    cur: List[List[str]] = []
    start = 0
    for i, row in enumerate(grid):
        if any(row):
            if not cur:
                start = i
            cur.append(row)
        elif cur:
            out.append((start, cur))
            cur = []
    if cur:
        out.append((start, cur))
    return out


def _col_segments(rows: List[List[str]]) -> List[Tuple[int, int]]:
    """Column spans separated by 2+ fully empty columns."""
    width = max(len(r) for r in rows)
    used = [any(c < len(r) and r[c] for r in rows) for c in range(width)]
    spans: List[Tuple[int, int]] = []
    c = 0
    while c < width:
        if not used[c]:
            c += 1
            continue
        start, gap, end = c, 0, c
        while c < width:
            if used[c]:
                end, gap = c, 0
            else:
                gap += 1
                if gap >= 2:
                    break
            c += 1
        spans.append((start, end))
    return spans


def _two_row_header(r0: List[str], r1: List[str], r2: Optional[List[str]]) -> bool:
    """r0 is a group row (gaps or repeated merged values) above r1's sub-headers, with data below."""
    if r2 is None or any(_is_value(v) for v in r0 + r1 if v):
        return False
    if sum(1 for v in r1 if v) < max(2, len(r1) // 2):
        return False
    grouped = any(not v for v in r0) or any(a and a == b for a, b in zip(r0, r0[1:]))
    return grouped and any(_is_value(v) for v in r2 if v)


def detect_tables(grid: List[List[str]], sheet: str) -> Tuple[List[SheetTable], List[str]]:
    """Split one sheet's grid into tables; returns (tables, note texts)."""
    tables: List[SheetTable] = []
    notes: List[str] = []
    grid = _trim(grid)
    pending: List[str] = []          # a short text-only block right above a table is that table's title
    for top, block in _blocks(grid):
        block_notes: List[str] = []
        block_tables = 0
        for c0, c1 in _col_segments(block):
            rows = [r[c0:c1 + 1] for r in block]
            rows = [r for r in rows if any(r)]
            # drop fully empty spacer columns inside the segment
            keep = [j for j in range(c1 - c0 + 1) if any(r[j] for r in rows)]
            rows = [[r[j] for j in keep] for r in rows]
            title_lines: List[str] = []
            while len(rows) > 1 and len(keep) > 1 and sum(1 for v in rows[0] if v) == 1:
                title_lines.append(next(v for v in rows[0] if v))
                rows = rows[1:]
            single_col_table = len(keep) == 1 and len(rows) >= 3      # e.g. a one-column CSV
            if (len(keep) < 2 and not single_col_table) or not rows:
                block_notes.extend(title_lines + [" ".join(v for v in r if v) for r in rows])
                continue
            if not title_lines and pending:
                title_lines, pending = pending, []
            header_rows = 1
            if len(rows) >= 3 and _two_row_header(rows[0], rows[1], rows[2]):
                header_rows = 2
            if all(_is_value(v) for v in rows[0] if v):
                header, body = [""] * len(keep), rows                    # no header row
            elif header_rows == 2:
                header = [(a if a == b or not b else f"{a} {b}" if a else b).strip() for a, b in zip(rows[0], rows[1])]
                body = rows[2:]
            else:
                header, body = list(rows[0]), rows[1:]
            kept: List[List[str]] = []
            dropped = 0
            for r in body:
                first = next((v for v in r if v), "")
                if _TOTAL.match(first) and any(_is_num(v) for v in r if v and v != first):
                    dropped += 1
                    continue
                kept.append(r)
            cr = f"{_col_letter(c0)}{top + 1}:{_col_letter(c1)}{top + len(block)}"
            tables.append(SheetTable(sheet=str(sheet), title=" ".join(title_lines)[:120], columns=header,
                                     rows=kept, cell_range=cr, dropped_totals=dropped))
            block_tables += 1
        notes.extend(pending)                       # an unused title candidate is just a note
        pending = []
        if block_notes and not block_tables and len(block_notes) <= 2:
            pending = block_notes
        else:
            notes.extend(block_notes)
    notes.extend(pending)
    return tables, notes


_DATE_HEADER = re.compile(r"\bdate\b|\bdt\b|\bdob\b|_date$|^date_", re.I)
_SERIAL_MIN, _SERIAL_MAX = 20000, 80000          # 1954-10-03 .. 2119-01-10: plausible business dates only


def _xlsb_dates(t: SheetTable) -> int:
    """xlsb keeps dates as day numbers. In columns whose header says "date", turn plausible serials into ISO dates;
    anything else (text dates, zeros, codes) is left as it is. Returns how many cells were converted."""
    n = 0
    for j, col in enumerate(t.columns):
        if not _DATE_HEADER.search(col or ""):
            continue
        for r in t.rows:
            v = r[j] if j < len(r) else ""
            try:
                f = float(v)
            except ValueError:
                continue
            if _SERIAL_MIN <= f <= _SERIAL_MAX:
                d = _dt.datetime(1899, 12, 30) + _dt.timedelta(days=f)
                r[j] = cell_text(d)
                n += 1
    return n


# ------------------------------------------------------------------ entry point
def read_workbook(blob: bytes, suffix: str) -> Workbook:
    suffix = suffix.lower()
    out = Workbook()
    if suffix in (".csv", ".tsv"):
        grids = _grids_csv(blob, suffix)
    elif suffix in (".xlsx", ".xlsm"):
        grids = _grids_xlsx(blob, out)
    elif suffix == ".xls":
        grids = _grids_xls(blob, out)
    elif suffix == ".xlsb":
        grids = _grids_xlsb(blob, out)
    else:
        raise ValueError(f"not a spreadsheet: {suffix}")
    for sheet, grid in grids:
        out.sheets.append(str(sheet))
        tables, notes = detect_tables(grid, str(sheet))
        if suffix == ".xlsb":
            fixed = sum(_xlsb_dates(t) for t in tables)
            if fixed:
                out.warnings.append(f"sheet '{sheet}': {fixed} Excel date serial number(s) in date columns were "
                                    "converted to dates")
        out.tables.extend(tables)
        out.notes.extend((str(sheet), n) for n in notes if n.strip())
        dropped = sum(t.dropped_totals for t in tables)
        if dropped:
            out.warnings.append(f"sheet '{sheet}': {dropped} total/subtotal row(s) left out so sums are not "
                                "counted twice")
        if len(tables) > 1:
            out.warnings.append(f"sheet '{sheet}' holds {len(tables)} separate tables; each is its own dataset")
    if not out.tables:
        raise ValueError("The spreadsheet has no data: every sheet is empty. Check that the file is the right one "
                         "and that its sheets contain a header row or values (formula-only cells without saved "
                         "results read as empty).")
    return out


def unique_columns(columns: Sequence[str]) -> List[str]:
    """Header cells as usable, unique column names (blank -> column_N, repeats -> name_2)."""
    out: List[str] = []
    seen: dict = {}
    for i, c in enumerate(columns, start=1):
        base = c.strip() or f"column_{i}"
        n = seen.get(base.lower(), 0)
        seen[base.lower()] = n + 1
        out.append(base if n == 0 else f"{base}_{n + 1}")
    return out


def table_frames(wb: Workbook) -> List[Tuple[str, Any]]:
    """[(label, DataFrame of strings with unique columns)] in workbook order."""
    import pandas as pd

    frames = []
    for t in wb.tables:
        cols = unique_columns(t.columns)
        frames.append((t.label, pd.DataFrame([r + [""] * (len(cols) - len(r)) for r in t.rows], columns=cols,
                                             dtype="string")))
    return frames
