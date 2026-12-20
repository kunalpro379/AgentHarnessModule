"""FinKosh Universal AutoViz & Analytics MCP Server.

Standalone MCP server powered by ``autoviz`` (``AutoViz_Class``), ``pandas``,
and ``FastMCP`` — zero dependency on ``Agents.Visualization``.
Supports SQL, CSV/TSV/Excel/JSON, inline payloads, Vega-Lite, SVG, Mermaid,
and sandboxed Python analytics.
"""
from __future__ import annotations

import csv
import json
import math
import re
import statistics
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

try:
    from mcp.server.mcpserver import MCPServer as _FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP as _FastMCP

try:
    from Agents.Tools.BaseTool import ToolContext, ToolOutput
except Exception:
    ToolContext = Any  # type: ignore[misc,assignment]
    ToolOutput = Any  # type: ignore[misc,assignment]

mcp = _FastMCP("finkosh-analytics-viz")


def _parse_rows(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [dict(r) for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        if isinstance(data.get("rows"), list):
            cols = data.get("columns") or []
            out: List[Dict[str, Any]] = []
            for r in data["rows"]:
                if isinstance(r, dict):
                    out.append(r)
                elif isinstance(r, (list, tuple)) and cols:
                    out.append(dict(zip(cols, r)))
            return out
        return [data]
    if isinstance(data, str) and data.strip():
        return [dict(r) for r in csv.DictReader(data.splitlines())]
    return []


def _assemble_dashboard(*, title: str, subtitle: str, blocks: List[Dict[str, Any]], sources: List[str]) -> Dict[str, Any]:
    return {
        "id": f"viz_{uuid.uuid4().hex[:10]}",
        "chart_type": "dashboard",
        "title": title,
        "subtitle": subtitle,
        "layout": "grid",
        "sources": [{"label": s, "title": s} for s in sources if s],
        "blocks": blocks,
        "created_at": time.time(),
    }


def _load_rows(source: str = "", query: str = "", max_rows: int = 1000) -> List[Dict[str, Any]]:
    """Load tabular rows from inline JSON/CSV, a local file, or FinKosh SQL."""
    src = (source or "").strip()
    if src.startswith("[") or src.startswith("{"):
        return _parse_rows(json.loads(src))[:max_rows]
    if query.strip() and not src:
        src = "sql:finance"
    if src.startswith("sql:") or (not Path(src).exists() and query.strip().upper().startswith(("SELECT", "WITH"))):
        db_kind = src.split(":", 1)[1].lower() if ":" in src else "finance"
        ws = Path(__file__).resolve().parents[2]
        if "credit" in db_kind or "fcreditgpt_" in query.lower():
            from Usecases.CreditGPT.Database.connection import CreditDatabaseConfig, CreditDatabaseManager

            db = CreditDatabaseManager(CreditDatabaseConfig.from_runtime(ws))
            return db.query(query)[:max_rows]
        from Usecases.Finance.Database.connection import DatabaseConfig, DatabaseManager

        db = DatabaseManager(DatabaseConfig.from_runtime(ws))
        with db.connection() as conn:
            rows = conn.execute(query).fetchall()
            return [dict(r) if isinstance(r, dict) else dict(zip([f"c{i}" for i in range(len(r))], r)) for r in rows[:max_rows]]

    p = Path(src)
    if p.is_file():
        sfx = p.suffix.lower()
        if sfx == ".json":
            return _parse_rows(json.loads(p.read_text(encoding="utf-8", errors="replace")))[:max_rows]
        if sfx in (".csv", ".tsv"):
            delim = "\t" if sfx == ".tsv" else ","
            with p.open("r", encoding="utf-8", errors="replace", newline="") as f:
                return [dict(r) for r in csv.DictReader(f, delimiter=delim)][:max_rows]
        if sfx in (".xlsx", ".xls"):
            import openpyxl

            wb = openpyxl.load_workbook(p, data_only=True, read_only=True)
            ws = wb.active
            it = ws.iter_rows(values_only=True)
            headers = [str(h or f"col_{i}") for i, h in enumerate(next(it, ()))]
            return [dict(zip(headers, r)) for _, r in zip(range(max_rows), it)]

    return _parse_rows(src)[:max_rows]


def _profile_rows(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {"row_count": 0, "columns": [], "sample": []}
    cols = list(rows[0].keys())
    profile: List[Dict[str, Any]] = []
    for c in cols[:40]:
        vals = [r.get(c) for r in rows if r.get(c) not in (None, "")]
        nums: List[float] = []
        for v in vals:
            try:
                nums.append(float(v))
            except Exception:
                pass
        is_num = len(nums) >= max(1, int(len(vals) * 0.7)) and len(nums) > 0
        info: Dict[str, Any] = {
            "name": c,
            "type": "numeric" if is_num else "categorical",
            "non_null": len(vals),
            "distinct": len({str(v) for v in vals}),
        }
        if is_num and nums:
            info.update({"min": min(nums), "max": max(nums), "sum": round(sum(nums), 2), "avg": round(sum(nums) / len(nums), 2)})
        profile.append(info)
    return {"row_count": len(rows), "columns": profile, "sample": rows[:8]}


@mcp.tool()
def inspect_any_data(source: str = "", query: str = "", limit: int = 25) -> str:
    """Inspect any data source (SQL query, CSV/Excel/JSON path, or inline JSON/CSV) and return schema, stats, and sample rows."""
    rows = _load_rows(source=source, query=query, max_rows=max(1, min(limit, 2000)))
    return json.dumps(_profile_rows(rows), ensure_ascii=False, default=str)


@mcp.tool()
def auto_analytical_dashboard(source: str = "", query: str = "", title: str = "Analytical Dashboard", goal: str = "", target_variable: str = "") -> str:
    """Use the `autoviz` library (`AutoViz_Class`) to automatically analyze any dataset and generate an interactive dashboard."""
    rows = _load_rows(source=source, query=query, max_rows=1000)
    if not rows:
        return json.dumps({"error": "No rows returned from source."})
    prof = _profile_rows(rows)
    num_cols = [c for c in prof["columns"] if c["type"] == "numeric"]

    blocks: List[Dict[str, Any]] = [
        {"type": "kpi", "label": "Records", "value": f"{prof['row_count']:,}", "width": "quarter"},
    ]
    for mc in num_cols[:3]:
        blocks.append({
            "type": "kpi",
            "label": mc["name"].replace("_", " ").title(),
            "value": f"{mc['sum']:,.2f}",
            "hint": f"avg {mc['avg']:,.2f} · max {mc['max']:,.2f}",
            "width": "quarter",
        })

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    if not hasattr(pd.DataFrame, "applymap"):
        pd.DataFrame.applymap = pd.DataFrame.map  # pandas 3.x compat for autoviz/pandas_dq
    from autoviz.AutoViz_Class import AutoViz_Class  # type: ignore

    df = pd.DataFrame(rows)
    for nc in num_cols:
        df[nc["name"]] = pd.to_numeric(df[nc["name"]], errors="coerce")

    svg_blocks: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            av = AutoViz_Class()
            av.AutoViz(
                filename="",
                sep=",",
                depVar=target_variable or "",
                dfte=df,
                header=0,
                verbose=0,
                lowess=False,
                chart_format="svg",
                max_rows_analyzed=1000,
                max_cols_analyzed=20,
                save_plot_dir=tmpdir,
            )
            for svg_path in sorted(Path(tmpdir).rglob("*.svg"))[:8]:
                svg_txt = svg_path.read_text(encoding="utf-8", errors="replace")
                if "<svg" in svg_txt:
                    svg_blocks.append({
                        "type": "svg_chart",
                        "title": svg_path.stem.replace("_", " ").title(),
                        "svg": svg_txt,
                        "width": "half",
                    })
        except Exception:
            pass

    if not svg_blocks and num_cols:
        # Clean matplotlib SVG fallback for tiny datasets where AutoViz skips all columns
        import io as _io

        cat_cols = [c["name"] for c in prof["columns"] if c["type"] != "numeric"]
        x_col = cat_cols[0] if cat_cols else None
        y_col = num_cols[0]["name"]
        fig, ax = plt.subplots(figsize=(6, 3.2))
        if x_col:
            grouped = df.groupby(x_col, dropna=False)[y_col].sum().head(12)
            grouped.plot(kind="bar", ax=ax, color="#111827")
        else:
            df[y_col].head(20).plot(kind="line", ax=ax, color="#111827")
        ax.set_title(title or y_col)
        plt.tight_layout()
        buf = _io.StringIO()
        fig.savefig(buf, format="svg")
        plt.close(fig)
        svg_blocks.append({"type": "svg_chart", "title": title or y_col, "svg": buf.getvalue(), "width": "full"})

    blocks.extend(svg_blocks)

    cols = [c["name"] for c in prof["columns"][:10]]
    blocks.append({
        "type": "table",
        "title": "Data Preview",
        "columns": cols,
        "rows": [{k: r.get(k) for k in cols} for r in rows[:25]],
        "width": "full",
    })
    if goal:
        blocks.append({"type": "markdown", "text": f"**Goal:** {goal}", "width": "full"})

    dash = _assemble_dashboard(
        title=title or "AutoViz Analytical Dashboard",
        subtitle=f"AutoViz · {prof['row_count']} rows · {len(prof['columns'])} columns",
        blocks=blocks,
        sources=[source or "sql"],
    )
    return json.dumps(dash, ensure_ascii=False, default=str)


@mcp.tool()
def render_universal_viz(spec_type: str, payload: str, title: str = "Custom Visualization") -> str:
    """Render any unrestricted visualization (vega_lite, svg, mermaid, or dashboard blocks JSON) for the UI."""
    kind = (spec_type or "vega_lite").strip().lower()
    raw = json.loads(payload) if payload.strip().startswith(("{", "[")) else payload
    if kind in ("vega_lite", "vega-lite", "vega"):
        block = {"type": "vega_lite", "title": title, "spec": raw, "width": "full"}
    elif kind in ("svg", "svg_chart"):
        block = {"type": "svg_chart", "title": title, "svg": str(raw), "width": "full"}
    elif kind == "mermaid":
        block = {"type": "markdown", "text": f"```mermaid\n{str(raw).strip()}\n```", "width": "full"}
    elif kind in ("blocks", "dashboard"):
        blocks = raw if isinstance(raw, list) else raw.get("blocks", [raw])
        return json.dumps(_assemble_dashboard(title=title, subtitle="Interactive MCP Visual", blocks=blocks, sources=[]), ensure_ascii=False, default=str)
    else:
        block = {"type": "markdown", "text": f"```json\n{json.dumps(raw, indent=2, default=str)}\n```", "width": "full"}

    return json.dumps({
        "id": f"viz_{uuid.uuid4().hex[:10]}",
        "chart_type": "custom_visual",
        "title": title,
        "layout": "grid",
        "blocks": [block],
    }, ensure_ascii=False, default=str)


@mcp.tool()
def compute_and_visualize(code: str, source: str = "", query: str = "", title: str = "Computed Visual") -> str:
    """Run sandboxed Python on loaded `rows` / `df` to compute any analytics and set `result` (blocks, vega_lite spec, or SVG)."""
    rows = _load_rows(source=source, query=query, max_rows=2000) if (source or query) else []
    import pandas as pd  # type: ignore

    env: Dict[str, Any] = {
        "rows": rows,
        "pd": pd,
        "df": pd.DataFrame(rows),
        "json": json,
        "math": math,
        "statistics": statistics,
        "assemble": _assemble_dashboard,
        "result": None,
    }
    safe_builtins = {
        "len": len, "sum": sum, "min": min, "max": max, "abs": abs, "round": round,
        "sorted": sorted, "enumerate": enumerate, "zip": zip, "range": range,
        "dict": dict, "list": list, "set": set, "tuple": tuple, "str": str,
        "int": int, "float": float, "bool": bool, "any": any, "all": all,
    }
    exec(compile(code, "<viz_sandbox>", "exec"), {"__builtins__": safe_builtins}, env)
    out = env.get("result")
    if isinstance(out, dict) and ("blocks" in out or "chart_type" in out):
        return json.dumps(out, ensure_ascii=False, default=str)
    if isinstance(out, dict) and ("$schema" in out or "mark" in out or "layer" in out):
        return render_universal_viz("vega_lite", json.dumps(out), title=title)
    if isinstance(out, list):
        return json.dumps(_assemble_dashboard(title=title, subtitle="Computed analytics", blocks=out, sources=[source or "computed"]), ensure_ascii=False, default=str)
    if isinstance(out, str) and "<svg" in out.lower():
        return render_universal_viz("svg_chart", out, title=title)
    return json.dumps({"title": title, "result": out}, ensure_ascii=False, default=str)


class DashboardStore:
    """File-backed store for generated dashboards under ``<root>/<owner_id>/<dashboard_id>.json``."""

    _SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, owner_id: str) -> Path:
        if not self._SAFE_ID.match(owner_id):
            raise ValueError("invalid owner id")
        d = self.root / owner_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save(self, owner_id: str, spec: Dict[str, Any], *, conversation_id: str = "") -> Dict[str, Any]:
        spec = {**spec, "owner_id": owner_id, "conversation_id": conversation_id}
        (self._dir(owner_id) / f"{spec['id']}.json").write_text(
            json.dumps(spec, ensure_ascii=False, default=str), encoding="utf-8"
        )
        return spec

    def list(self, owner_id: str) -> List[Dict[str, Any]]:
        out = []
        for f in sorted(self._dir(owner_id).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            out.append({
                "id": d.get("id"),
                "title": d.get("title"),
                "subtitle": d.get("subtitle"),
                "blocks": len(d.get("blocks") or []),
                "conversation_id": d.get("conversation_id"),
                "created_at": d.get("created_at"),
            })
        return out

    def get(self, owner_id: str, dashboard_id: str) -> Optional[Dict[str, Any]]:
        if not self._SAFE_ID.match(dashboard_id):
            return None
        f = self._dir(owner_id) / f"{dashboard_id}.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None

    def delete(self, owner_id: str, dashboard_id: str) -> bool:
        if not self._SAFE_ID.match(dashboard_id):
            return False
        f = self._dir(owner_id) / f"{dashboard_id}.json"
        if f.is_file():
            f.unlink()
            return True
        return False


def register_autoviz(
    registry: Any,
    *,
    run_query: Optional[Callable[[str], List[Dict[str, Any]]]] = None,
    unit_rules: Optional[Mapping[str, str]] = None,
    collector: Optional[List[Dict[str, Any]]] = None,
    store: Any = None,
    owner_id: str = "",
    conversation_id: str = "",
    audit: Any = None,
    query_hint: str = "",
) -> None:
    """Register the AutoViz MCP tools onto an in-process ToolRegistry."""
    from Agents.HITL.Permission import Risk
    from Agents.Tools.BaseTool import ToolContext, ToolOutput

    def _emit_viz_json(raw_json: str) -> ToolOutput:
        try:
            spec = json.loads(raw_json)
            if isinstance(spec, dict) and ("blocks" in spec or "chart_type" in spec):
                if collector is not None:
                    collector.append(spec)
                if store is not None and owner_id and spec.get("chart_type") == "dashboard":
                    try:
                        store.save(owner_id, spec, conversation_id=conversation_id)
                    except Exception:
                        pass
            return ToolOutput(raw_json, data={"visualization": spec} if isinstance(spec, dict) else None)
        except Exception:
            return ToolOutput(raw_json)

    def _resolve_source_or_sql(source: str, sql: str) -> tuple[str, str]:
        if sql and sql.strip() and run_query is not None:
            rows = run_query(sql.strip())
            return json.dumps(rows, default=str), ""
        return source, sql

    def _inspect(ctx: ToolContext, source: str = "", query: str = "", limit: int = 25) -> ToolOutput:
        """Inspect any data source (SQL query, CSV/Excel/JSON path, or inline JSON/CSV)."""
        src, q = _resolve_source_or_sql(source, query)
        return ToolOutput(inspect_any_data(source=src, query=q, limit=limit))

    def _auto_dash(ctx: ToolContext, source: str = "", query: str = "", title: str = "Analytical Dashboard", goal: str = "", target_variable: str = "") -> ToolOutput:
        """Automatically analyze any dataset with AutoViz and generate an interactive multi-panel dashboard."""
        src, q = _resolve_source_or_sql(source, query)
        return _emit_viz_json(auto_analytical_dashboard(source=src, query=q, title=title, goal=goal, target_variable=target_variable))

    def _render_viz(ctx: ToolContext, spec_type: str, payload: str, title: str = "Custom Visualization") -> ToolOutput:
        """Render any unrestricted visualization (vega_lite, svg, mermaid, or dashboard blocks JSON)."""
        return _emit_viz_json(render_universal_viz(spec_type=spec_type, payload=payload, title=title))

    def _compute_viz(ctx: ToolContext, code: str, source: str = "", query: str = "", title: str = "Computed Visual") -> ToolOutput:
        """Run sandboxed Python on loaded rows/df to compute custom analytics and render any visual."""
        src, q = _resolve_source_or_sql(source, query)
        return _emit_viz_json(compute_and_visualize(code=code, source=src, query=q, title=title))

    def _autoviz_compat(ctx: ToolContext, data: Any = None, sql: str = "", title: str = "Analytical Dashboard", goal: str = "") -> ToolOutput:
        """Auto-visualize any data or SQL query using the AutoViz MCP engine."""
        src = json.dumps(data, default=str) if data is not None and not isinstance(data, str) else str(data or "")
        src, q = _resolve_source_or_sql(src, sql)
        return _emit_viz_json(auto_analytical_dashboard(source=src, query=q, title=title, goal=goal))

    registry.register(_inspect, name="inspect_any_data", risk=Risk.READ)
    registry.register(_auto_dash, name="auto_analytical_dashboard", risk=Risk.READ)
    registry.register(_render_viz, name="render_universal_viz", risk=Risk.READ)
    registry.register(_compute_viz, name="compute_and_visualize", risk=Risk.READ)
    registry.register(_autoviz_compat, name="autoviz", risk=Risk.READ)


if __name__ == "__main__":
    mcp.run()
