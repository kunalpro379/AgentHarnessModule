"""FinKosh Excel MCP Server — full workbook creation, formula editing, validation, repair, and native charts."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl
try:
    from mcp.server.mcpserver import MCPServer as _FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP as _FastMCP
from openpyxl.chart import AreaChart, BarChart, DoughnutChart, LineChart, PieChart, RadarChart, Reference, ScatterChart, Series
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import column_index_from_string, coordinate_to_tuple, get_column_letter

mcp = _FastMCP("finkosh-excel")

_INVALID_SHEET_CHARS = re.compile(r"[\\/*?:\[\]]")


def _safe_sheet_title(name: str, existing: set[str]) -> str:
    clean = _INVALID_SHEET_CHARS.sub("-", (name or "Sheet").strip())[:31] or "Sheet"
    candidate = clean
    idx = 2
    while candidate in existing:
        suffix = f"_{idx}"
        candidate = clean[: 31 - len(suffix)] + suffix
        idx += 1
    existing.add(candidate)
    return candidate


def _coerce_excel_value(val: Any) -> Any:
    if isinstance(val, str):
        s = val.strip()
        if s.startswith("="):
            return s
        # Numeric strings with plain digits/decimals convert cleanly so formulas work
        if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
            return int(s) if "." not in s else float(s)
    return val


def _apply_header_style(cell: Any, *, bg_hex: str = "1E3A5F", fg_hex: str = "FFFFFF") -> None:
    cell.font = Font(bold=True, color=fg_hex, size=10)
    cell.fill = PatternFill(start_color=bg_hex, end_color=bg_hex, fill_type="solid")
    cell.alignment = Alignment(horizontal="left", vertical="center")


def _auto_fit_columns(ws: Any) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val_str = str(cell.value or "")
            if val_str.startswith("="):
                val_str = "0000000000"
            max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 48)


def _add_native_chart(
    ws: Any,
    *,
    chart_type: str = "bar",
    title: str = "Chart",
    cat_col: int = 1,
    data_cols: Optional[List[int]] = None,
    position: Optional[str] = None,
    max_row: Optional[int] = None,
) -> Dict[str, Any]:
    last_row = max_row or ws.max_row or 1
    if last_row < 2:
        return {"skipped": "need at least 2 rows for chart"}
    cols = data_cols or [c for c in range(2, min((ws.max_column or 2) + 1, 6))]
    if not cols:
        return {"skipped": "no data columns"}
    kind = (chart_type or "bar").lower()
    chart_cls = {"line": LineChart, "pie": PieChart, "area": AreaChart}.get(kind, BarChart)
    chart = chart_cls()
    chart.title = title or "Chart"
    chart.style = 10
    data_ref = Reference(ws, min_col=min(cols), max_col=max(cols), min_row=1, max_row=last_row)
    cats_ref = Reference(ws, min_col=cat_col, min_row=2, max_row=last_row)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    anchor = position or f"{get_column_letter((ws.max_column or 4) + 2)}2"
    ws.add_chart(chart, anchor)
    return {"type": kind, "title": chart.title, "anchor": anchor}


def build_excel_workbook_file(
    output_path: Path,
    sheets: List[Dict[str, Any]],
) -> Path:
    """Create a rich styled OpenPyXL workbook with formulas, formatting, and native charts."""
    wb = openpyxl.Workbook()
    first = True
    used_names: set[str] = set()
    for sheet_spec in sheets or [{"name": "Data", "columns": ["Status"], "rows": [["Empty"]]}]:
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = _safe_sheet_title(str(sheet_spec.get("name") or "Sheet"), used_names)

        cols = [str(c) for c in (sheet_spec.get("columns") or sheet_spec.get("headers") or [])]
        rows = sheet_spec.get("rows") or []
        number_formats: Dict[str, str] = dict(sheet_spec.get("number_formats") or {})
        col_widths: Dict[str, int] = dict(sheet_spec.get("col_widths") or {})

        if cols:
            ws.append(cols)
            for idx, _ in enumerate(cols, 1):
                _apply_header_style(ws.cell(row=1, column=idx))

        start_data_row = 2 if cols else 1
        for r_idx, row in enumerate(rows, start=start_data_row):
            values = [_coerce_excel_value(v) for v in (row if isinstance(row, (list, tuple)) else [row])]
            ws.append(values)
            for c_idx in range(1, len(values) + 1):
                cell = ws.cell(row=r_idx, column=c_idx)
                col_name = cols[c_idx - 1] if c_idx - 1 < len(cols) else ""
                fmt = number_formats.get(col_name) or number_formats.get(str(c_idx))
                if fmt:
                    cell.number_format = fmt

        data_end_row = ws.max_row
        # Optional summary formula row
        summary_spec = sheet_spec.get("summary_row")
        if isinstance(summary_spec, dict) and cols and data_end_row >= start_data_row:
            sum_row_idx = data_end_row + 1
            ws.cell(row=sum_row_idx, column=1, value=str(summary_spec.get("_label") or "Total")).font = Font(bold=True)
            for c_idx, cname in enumerate(cols, 1):
                agg = summary_spec.get(cname)
                if agg:
                    fn = str(agg).upper()
                    if fn in {"SUM", "AVERAGE", "AVG", "MIN", "MAX", "COUNT"}:
                        xl_fn = "AVERAGE" if fn == "AVG" else fn
                        col_let = get_column_letter(c_idx)
                        c = ws.cell(row=sum_row_idx, column=c_idx, value=f"={xl_fn}({col_let}{start_data_row}:{col_let}{data_end_row})")
                        c.font = Font(bold=True)
                        c.fill = PatternFill(start_color="EEF2F7", end_color="EEF2F7", fill_type="solid")
                        if cname in number_formats:
                            c.number_format = number_formats[cname]

        if cols and sheet_spec.get("freeze_panes", True):
            ws.freeze_panes = "A2"
        if cols and sheet_spec.get("auto_filter", True) and data_end_row >= 2:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{data_end_row}"

        _auto_fit_columns(ws)
        for cname, w in col_widths.items():
            if cname in cols:
                ws.column_dimensions[get_column_letter(cols.index(cname) + 1)].width = int(w)

        for ch in sheet_spec.get("charts") or []:
            if not isinstance(ch, dict):
                continue
            cat_col = int(ch.get("cat_col") or 1)
            dcols = ch.get("data_cols")
            if not dcols and ch.get("data_col"):
                dcols = [int(ch["data_col"])]
            elif not dcols and cols:
                dcols = [i + 1 for i, c in enumerate(cols) if i > 0][:3]
            _add_native_chart(
                ws,
                chart_type=str(ch.get("type") or "bar"),
                title=str(ch.get("title") or ws.title),
                cat_col=cat_col,
                data_cols=dcols,
                position=ch.get("position"),
                max_row=data_end_row,
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def inspect_excel_workbook_data(path: Path, max_rows: int = 200) -> Dict[str, Any]:
    """Read sheets returning both formula expressions and cached values."""
    wb_formulas = openpyxl.load_workbook(str(path), data_only=False, read_only=True)
    wb_vals = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    sheets_out: List[Dict[str, Any]] = []
    for name in wb_formulas.sheetnames:
        ws_f = wb_formulas[name]
        ws_v = wb_vals[name] if name in wb_vals.sheetnames else ws_f
        raw_rows = list(ws_f.iter_rows(values_only=True))
        val_rows = list(ws_v.iter_rows(values_only=True))
        if not raw_rows:
            sheets_out.append({"name": name, "columns": [], "rows": [], "formulas": [], "row_count": 0})
            continue
        columns = [str(c if c is not None else f"Col{i+1}") for i, c in enumerate(raw_rows[0])]
        data_rows = []
        formula_rows = []
        for idx in range(1, min(len(raw_rows), max_rows + 1)):
            f_row = raw_rows[idx]
            v_row = val_rows[idx] if idx < len(val_rows) else f_row
            row_vals = []
            row_forms = []
            for ci in range(len(columns)):
                raw_cell = f_row[ci] if ci < len(f_row) else None
                val_cell = v_row[ci] if ci < len(v_row) else raw_cell
                if isinstance(raw_cell, str) and raw_cell.startswith("="):
                    row_forms.append(raw_cell)
                    row_vals.append(val_cell if val_cell is not None else raw_cell)
                else:
                    row_forms.append(None)
                    row_vals.append("" if raw_cell is None else raw_cell)
            data_rows.append(row_vals)
            formula_rows.append(row_forms)
        sheets_out.append({
            "name": name,
            "columns": columns,
            "rows": data_rows,
            "formulas": formula_rows,
            "row_count": max(0, len(raw_rows) - 1),
        })
    wb_formulas.close()
    wb_vals.close()
    return {"path": str(path), "sheets": sheets_out}


def automate_excel_workbook(
    src_path: Path,
    operations: List[Dict[str, Any]],
    dest_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Apply live automation operations to an Excel workbook and save to dest_path."""
    wb = openpyxl.load_workbook(str(src_path), data_only=False)
    applied: List[Dict[str, Any]] = []

    def _get_sheet(name: Optional[str]) -> Any:
        if name and name in wb.sheetnames:
            return wb[name]
        return wb.active

    for idx, op in enumerate(operations or []):
        if not isinstance(op, dict):
            continue
        kind = str(op.get("op") or op.get("action") or "").strip().lower()
        ws = _get_sheet(op.get("sheet"))

        if kind in {"set_cell", "set_formula"}:
            cell_ref = str(op.get("cell") or "A1").upper()
            val = _coerce_excel_value(op.get("value") if "value" in op else op.get("formula"))
            ws[cell_ref].value = val
            if op.get("number_format"):
                ws[cell_ref].number_format = str(op["number_format"])
            applied.append({"step": idx, "op": kind, "sheet": ws.title, "cell": cell_ref, "value": val})

        elif kind == "set_range":
            start_cell = str(op.get("start_cell") or "A2").upper()
            start_row, start_col = coordinate_to_tuple(start_cell)
            matrix = op.get("values") or []
            for r_off, row_vals in enumerate(matrix):
                for c_off, val in enumerate(row_vals if isinstance(row_vals, (list, tuple)) else [row_vals]):
                    ws.cell(row=start_row + r_off, column=start_col + c_off, value=_coerce_excel_value(val))
            applied.append({"step": idx, "op": kind, "sheet": ws.title, "start_cell": start_cell, "rows": len(matrix)})

        elif kind == "append_rows":
            rows = op.get("rows") or []
            for r in rows:
                ws.append([_coerce_excel_value(v) for v in (r if isinstance(r, (list, tuple)) else [r])])
            applied.append({"step": idx, "op": kind, "sheet": ws.title, "added": len(rows)})

        elif kind == "add_column_formula":
            header = str(op.get("header") or "Calculated")
            tmpl = str(op.get("formula_template") or "=B{row}")
            new_col = (ws.max_column or 0) + 1
            h_cell = ws.cell(row=1, column=new_col, value=header)
            _apply_header_style(h_cell)
            for r in range(2, (ws.max_row or 1) + 1):
                c = ws.cell(row=r, column=new_col, value=tmpl.replace("{row}", str(r)))
                if op.get("number_format"):
                    c.number_format = str(op["number_format"])
            _auto_fit_columns(ws)
            applied.append({"step": idx, "op": kind, "sheet": ws.title, "column": header, "col_letter": get_column_letter(new_col)})

        elif kind == "add_summary_row":
            aggs = op.get("aggs") or {}
            label = str(op.get("label") or "Total")
            headers = [str(ws.cell(row=1, column=c).value or "") for c in range(1, (ws.max_column or 1) + 1)]
            end_row = ws.max_row or 1
            sum_row = end_row + 1
            ws.cell(row=sum_row, column=1, value=label).font = Font(bold=True)
            for c_idx, h in enumerate(headers, 1):
                fn = aggs.get(h)
                if fn:
                    xl_fn = "AVERAGE" if str(fn).upper() == "AVG" else str(fn).upper()
                    col_let = get_column_letter(c_idx)
                    c = ws.cell(row=sum_row, column=c_idx, value=f"={xl_fn}({col_let}2:{col_let}{end_row})")
                    c.font = Font(bold=True)
            applied.append({"step": idx, "op": kind, "sheet": ws.title, "row": sum_row})

        elif kind == "highlight_rows":
            col_name = str(op.get("column") or "")
            cond = str(op.get("condition") or "gt").lower()
            threshold = op.get("threshold")
            fill_hex = str(op.get("fill_color") or "FEF3C7").lstrip("#")
            headers = [str(ws.cell(row=1, column=c).value or "") for c in range(1, (ws.max_column or 1) + 1)]
            if col_name in headers:
                t_col = headers.index(col_name) + 1
                fill = PatternFill(start_color=fill_hex, end_color=fill_hex, fill_type="solid")
                hits = 0
                for r in range(2, (ws.max_row or 1) + 1):
                    v = ws.cell(row=r, column=t_col).value
                    match = False
                    try:
                        if cond == "gt" and float(v) > float(threshold):
                            match = True
                        elif cond == "lt" and float(v) < float(threshold):
                            match = True
                        elif cond == "gte" and float(v) >= float(threshold):
                            match = True
                        elif cond == "eq" and str(v) == str(threshold):
                            match = True
                        elif cond == "contains" and str(threshold).lower() in str(v or "").lower():
                            match = True
                    except Exception:
                        pass
                    if match:
                        hits += 1
                        for c_idx in range(1, len(headers) + 1):
                            ws.cell(row=r, column=c_idx).fill = fill
                applied.append({"step": idx, "op": kind, "sheet": ws.title, "matched_rows": hits})

        elif kind == "sort_sheet":
            col_name = str(op.get("by_column") or "")
            desc = bool(op.get("descending", False))
            headers = [str(ws.cell(row=1, column=c).value or "") for c in range(1, (ws.max_column or 1) + 1)]
            if col_name in headers and (ws.max_row or 0) > 2:
                sort_idx = headers.index(col_name)
                data = [
                    [ws.cell(row=r, column=c).value for c in range(1, len(headers) + 1)]
                    for r in range(2, (ws.max_row or 1) + 1)
                ]
                def _sort_key(row_vals: List[Any]) -> tuple:
                    val = row_vals[sort_idx]
                    try:
                        return (0, float(val), str(val))
                    except Exception:
                        return (1, 0.0, str(val or "").lower())
                data.sort(key=_sort_key, reverse=desc)
                for r_off, row_vals in enumerate(data, start=2):
                    for c_off, val in enumerate(row_vals, start=1):
                        ws.cell(row=r_off, column=c_off, value=val)
                applied.append({"step": idx, "op": kind, "sheet": ws.title, "by": col_name, "descending": desc})

        elif kind == "add_chart":
            headers = [str(ws.cell(row=1, column=c).value or "") for c in range(1, (ws.max_column or 1) + 1)]
            cat_col = int(op.get("cat_col") or 1)
            data_cols = []
            for dc in (op.get("data_cols") or []):
                if isinstance(dc, int):
                    data_cols.append(dc)
                elif str(dc) in headers:
                    data_cols.append(headers.index(str(dc)) + 1)
                else:
                    try:
                        data_cols.append(column_index_from_string(str(dc)))
                    except Exception:
                        pass
            res = _add_native_chart(
                ws,
                chart_type=str(op.get("type") or "bar"),
                title=str(op.get("title") or "Chart"),
                cat_col=cat_col,
                data_cols=data_cols or None,
                position=op.get("position"),
            )
            applied.append({"step": idx, "op": kind, "sheet": ws.title, **res})

        elif kind == "add_sheet":
            title = _safe_sheet_title(str(op.get("name") or "NewSheet"), set(wb.sheetnames))
            new_ws = wb.create_sheet(title=title)
            cols = op.get("columns") or []
            if cols:
                new_ws.append(cols)
                for c_idx in range(1, len(cols) + 1):
                    _apply_header_style(new_ws.cell(row=1, column=c_idx))
            for r in op.get("rows") or []:
                new_ws.append([_coerce_excel_value(v) for v in r])
            _auto_fit_columns(new_ws)
            applied.append({"step": idx, "op": kind, "sheet": title})

    out = dest_path or src_path
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    wb.close()
    return {"path": str(out), "operations_applied": applied}


def validate_excel_file(path: Path) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    sheets_summary: List[Dict[str, Any]] = []
    wb = openpyxl.load_workbook(str(path), data_only=False)
    for name in wb.sheetnames:
        ws = wb[name]
        f_count = 0
        err_cells: List[str] = []
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str):
                    if v.startswith("="):
                        f_count += 1
                    elif v in {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!"}:
                        err_cells.append(f"{cell.coordinate}:{v}")
        if err_cells:
            errors.append(f"Sheet '{name}' contains Excel formula error tokens: {', '.join(err_cells[:10])}")
        if (ws.max_row or 0) == 0:
            warnings.append(f"Sheet '{name}' is empty")
        sheets_summary.append({
            "sheet": name,
            "rows": ws.max_row or 0,
            "cols": ws.max_column or 0,
            "formulas": f_count,
            "charts": len(getattr(ws, "_charts", [])),
        })
    wb.close()
    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "sheets": sheets_summary}


@mcp.tool()
def create_excel_workbook(filename: str, sheets: List[Dict[str, Any]]) -> str:
    """Create a styled multi-sheet Excel (.xlsx) workbook with formulas and native charts."""
    out_path = Path(filename).resolve()
    build_excel_workbook_file(out_path, sheets)
    return json.dumps({"ok": True, "path": str(out_path), "sheets": len(sheets)}, ensure_ascii=False)


@mcp.tool()
def read_excel_workbook(path: str, max_rows: int = 100) -> str:
    """Read sheets, headers, values, and Excel formulas from an existing .xlsx workbook."""
    p = Path(path).resolve()
    if not p.is_file():
        return json.dumps({"error": f"File not found: {p}"})
    return json.dumps(inspect_excel_workbook_data(p, max_rows=max_rows), default=str)


@mcp.tool()
def append_excel_rows(path: str, sheet_name: str, rows: List[List[Any]]) -> str:
    """Append rows to an existing Excel sheet and save."""
    p = Path(path).resolve()
    if not p.is_file():
        return json.dumps({"error": f"File not found: {p}"})
    res = automate_excel_workbook(p, [{"op": "append_rows", "sheet": sheet_name, "rows": rows}], p)
    return json.dumps({"ok": True, **res})


@mcp.tool()
def edit_excel_cells(path: str, operations: List[Dict[str, Any]], output_path: Optional[str] = None) -> str:
    """Apply live Excel automation edits (set_cell, set_formula, add_column_formula, highlight_rows, sort_sheet, add_chart)."""
    p = Path(path).resolve()
    if not p.is_file():
        return json.dumps({"error": f"File not found: {p}"})
    dest = Path(output_path).resolve() if output_path else p
    res = automate_excel_workbook(p, operations, dest)
    return json.dumps({"ok": True, **res}, default=str)


@mcp.tool()
def validate_excel_workbook(path: str) -> str:
    """Audit an Excel workbook for formula errors, empty sheets, and structure stats."""
    p = Path(path).resolve()
    if not p.is_file():
        return json.dumps({"error": f"File not found: {p}"})
    return json.dumps(validate_excel_file(p))


@mcp.tool()
def repair_excel_workbook(path: str, output_path: Optional[str] = None) -> str:
    """Rebuild and re-save a workbook with sanitized sheet titles and clean OOXML XML."""
    p = Path(path).resolve()
    if not p.is_file():
        return json.dumps({"error": f"File not found: {p}"})
    dest = Path(output_path).resolve() if output_path else p
    wb = openpyxl.load_workbook(str(p), data_only=False)
    used: set[str] = set()
    for ws in wb.worksheets:
        ws.title = _safe_sheet_title(ws.title, used)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dest))
    wb.close()
    return json.dumps({"ok": True, "repaired_path": str(dest), "sheets": len(used)})


@mcp.tool()
def plot_excel_chart(
    path: str,
    sheet_name: str,
    chart_type: str = "bar",
    title: str = "Chart",
    cat_col: int = 1,
    data_cols: Optional[List[int]] = None,
    position: Optional[str] = None,
    max_row: Optional[int] = None,
    grouping: str = "clustered",
    style: int = 10,
    show_legend: bool = True,
    data_labels: bool = False,
    width: float = 16.0,
    height: float = 9.0,
    output_path: Optional[str] = None,
) -> str:
    """Plot an advanced native Excel chart (bar, col, line, pie, doughnut, area, scatter, radar) onto a sheet."""
    p = Path(path).resolve()
    if not p.is_file():
        return json.dumps({"error": f"File not found: {p}"})
    dest = Path(output_path).resolve() if output_path else p
    wb = openpyxl.load_workbook(str(p))
    ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
    last_row = max_row or ws.max_row or 1
    if last_row < 2:
        wb.close()
        return json.dumps({"error": "Need at least 2 rows (header + data) to plot a chart"})
    cols = data_cols or [c for c in range(2, min((ws.max_column or 2) + 1, 8))]
    kind = (chart_type or "bar").strip().lower()
    if kind in ("bar", "col", "column"):
        chart = BarChart()
        chart.type = "bar" if kind == "bar" else "col"
        if grouping in ("clustered", "stacked", "percentStacked"):
            chart.grouping = grouping
    elif kind == "line":
        chart = LineChart()
    elif kind == "pie":
        chart = PieChart()
    elif kind == "doughnut":
        chart = DoughnutChart()
    elif kind == "area":
        chart = AreaChart()
    elif kind == "radar":
        chart = RadarChart()
    elif kind == "scatter":
        chart = ScatterChart()
    else:
        chart = BarChart()
    chart.title = title or "Chart"
    chart.style = int(style or 10)
    chart.width = float(width or 16.0)
    chart.height = float(height or 9.0)
    if not show_legend:
        chart.legend = None
    cats_ref = Reference(ws, min_col=cat_col, min_row=2, max_row=last_row)
    if kind == "scatter":
        xvalues = Reference(ws, min_col=cat_col, min_row=2, max_row=last_row)
        for col_idx in cols:
            yvalues = Reference(ws, min_col=col_idx, min_row=1, max_row=last_row)
            series = Series(yvalues, xvalues, title_from_data=True)
            chart.series.append(series)
    else:
        for col_idx in cols:
            data_ref = Reference(ws, min_col=col_idx, min_row=1, max_row=last_row)
            chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
    if data_labels:
        chart.dataLabels = DataLabelList()
        chart.dataLabels.showVal = True
    anchor = position or f"{get_column_letter((ws.max_column or 4) + 2)}2"
    ws.add_chart(chart, anchor)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dest))
    wb.close()
    return json.dumps({
        "ok": True,
        "path": str(dest),
        "sheet": ws.title,
        "chart_type": kind,
        "title": str(title or "Chart"),
        "anchor": anchor,
        "data_cols": cols,
    })


@mcp.tool()
def create_excel_dashboard(
    filename: str,
    title: str,
    kpis: Optional[List[Dict[str, Any]]] = None,
    sheets: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Create a multi-sheet executive Excel dashboard with KPI summary cards, formulas, and native charts."""
    out_path = Path(filename).resolve()
    summary_rows: List[List[Any]] = []
    for item in (kpis or []):
        summary_rows.append([
            str(item.get("label", "Metric")),
            item.get("value", 0),
            str(item.get("unit", "")),
            str(item.get("note", "")),
        ])
    all_sheets: List[Dict[str, Any]] = []
    if summary_rows:
        all_sheets.append({
            "name": "Executive_Summary",
            "title": title,
            "headers": ["KPI", "Value", "Unit", "Notes"],
            "rows": summary_rows,
        })
    all_sheets.extend(sheets or [])
    if not all_sheets:
        all_sheets.append({"name": "Dashboard", "headers": ["Metric", "Value"], "rows": [["Status", "Ready"]]})
    build_excel_workbook_file(out_path, all_sheets)
    return json.dumps({"ok": True, "path": str(out_path), "title": title, "sheets": len(all_sheets)})


if __name__ == "__main__":
    mcp.run()
