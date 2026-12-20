"""Agent tools for Apache Superset. Thin wrappers over DataAnalytics/superset/service.py (same service the portal uses)."""
from __future__ import annotations

import functools
import json
from typing import Any, Dict, List, Optional

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry
from Application.DataAnalytics.contracts import Filter
from Application.DataAnalytics.superset import SupersetError, SupersetService

SUPERSET_TOOL_NAMES = (
    "superset_status", "superset_catalog", "superset_dataset_fields", "superset_query", "superset_pivot",
    "superset_compare", "superset_drill_through", "superset_run_sql", "superset_create_chart", "superset_create_dashboard",
)
PREVIEW = 30

_default: Optional[SupersetService] = None


def default_service() -> SupersetService:
    global _default
    if _default is None:
        _default = SupersetService()
    return _default


def _env(ok: bool = True, data: Any = None, summary: str = "", error: Optional[Dict[str, Any]] = None,
         next_actions: Optional[List[Dict[str, str]]] = None) -> ToolOutput:
    body = {"ok": ok, "status": "done" if ok else "failed", "data": data if data is not None else {}, "summary": summary,
            "warnings": [], "next_actions": next_actions or [], "error": error}
    return ToolOutput(json.dumps(body, ensure_ascii=False, default=str), is_error=not ok, data=body)


def _fail(e: SupersetError) -> ToolOutput:
    return _env(False, summary=e.message, error=e.as_dict())


def _filters(raw: str) -> List[Filter]:
    from Agents.Tools.AnalyticsTools import parse_filters   # same tolerant parser as the analytics tools

    return parse_filters(raw)


def _names(raw: str) -> List[str]:
    return [p.strip() for p in (raw or "").split(",") if p.strip()]


def _values(raw: str) -> List[Dict[str, str]]:
    out = []
    for tok in _names(raw) or ["count"]:
        agg, _, col = tok.partition(":")
        out.append({"agg": agg.strip().lower() or "count", "column": col.strip()})
    return out


def register_superset_tools(registry: ToolRegistry, service: Optional[SupersetService] = None) -> None:
    S = service or default_service()

    def guarded(fn):
        def run(ctx: ToolContext, **kw) -> ToolOutput:
            try:
                return fn(ctx, **kw)
            except SupersetError as e:
                return _fail(e)
            except (ValueError, TypeError, KeyError) as e:
                return _env(False, summary="bad request", error={"code": "BAD_REQUEST", "message": str(e)[:300],
                                                                 "hint": "filters_json is a JSON list of {field, op, value}"})
        return functools.wraps(fn)(run)

    @guarded
    def superset_status(ctx: ToolContext) -> ToolOutput:
        """Check whether Apache Superset is configured, reachable and authenticated. Call first."""
        st = S.status()
        ok = st["configured"] and st["reachable"] and st["authenticated"]
        return _env(True, st, "Superset is ready" if ok else "Superset is not ready: " + st.get("hint", "see data.error"),
                    next_actions=[{"tool": "superset_catalog", "why": "list databases, datasets, charts, dashboards"}] if ok else [])

    @guarded
    def superset_catalog(ctx: ToolContext, kind: str = "datasets") -> ToolOutput:
        """List Superset objects. kind: databases | datasets | charts | dashboards."""
        fn = {"databases": S.databases, "datasets": S.datasets, "charts": S.charts, "dashboards": S.dashboards}.get(kind)
        if fn is None:
            return _env(False, summary="unknown kind", error={"code": "BAD_KIND", "message": kind,
                                                               "hint": "databases | datasets | charts | dashboards"})
        items = fn()
        return _env(data={kind: items}, summary=f"{len(items)} {kind}",
                    next_actions=[{"tool": "superset_dataset_fields", "why": "see columns and metrics of a dataset"}])

    @guarded
    def superset_dataset_fields(ctx: ToolContext, dataset_id: int) -> ToolOutput:
        """Columns (type, time flag) and saved metrics of a Superset dataset. Use before querying."""
        d = S.dataset_fields(int(dataset_id))
        return _env(data=d, summary=f"{d['name']}: {len(d['columns'])} columns, {len(d['metrics'])} metrics")

    @guarded
    def superset_query(ctx: ToolContext, dataset_id: int, columns: str = "", values: str = "count",
                       filters_json: str = "", limit: int = 200) -> ToolOutput:
        """Group-by query on a Superset dataset. columns = dimensions to group by (dice), values = 'agg:column,...'
        (sum/avg/min/max/count/count_distinct), filters_json = slice, e.g. [{"field":"region","op":"eq","value":"West"}]."""
        r = S.query(int(dataset_id), columns=_names(columns), values=_values(values), filters=_filters(filters_json),
                    limit=int(limit))
        return _env(data={**r, "rows": r["rows"][:PREVIEW]}, summary=f"{r['row_count']} row(s)" + (", truncated" if r["truncated"] else ""))

    @guarded
    def superset_pivot(ctx: ToolContext, dataset_id: int, rows: str, values: str = "count", columns: str = "",
                       filters_json: str = "") -> ToolOutput:
        """Pivot table on a Superset dataset: row fields x optional one column field x measures; filters slice and dice."""
        p = S.pivot(int(dataset_id), _names(rows), columns.strip(), _values(values), _filters(filters_json))
        return _env(data={**p, "matrix": p["matrix"][:PREVIEW]},
                    summary=f"{len(p['matrix'])} row group(s), grand total {p['grand_total']:,.2f}",
                    next_actions=[{"tool": "superset_create_chart", "why": "save this view as a Superset chart"}])

    @guarded
    def superset_compare(ctx: ToolContext, dataset_id: int, measure: str, segment_a_json: str, segment_b_json: str,
                         by: str = "") -> ToolOutput:
        """Compare one measure (agg:column) between two segments, each a filters JSON list; optional group-by field."""
        m = _values(measure)[0]
        r = S.compare(int(dataset_id), m, _filters(segment_a_json), _filters(segment_b_json), by.strip())
        return _env(data=r, summary=f"A={r['A']['total']}, B={r['B']['total']}, delta={r['delta']} ({r['delta_pct']}%)")

    @guarded
    def superset_drill_through(ctx: ToolContext, dataset_id: int, filters_json: str = "", columns: str = "",
                               limit: int = 20) -> ToolOutput:
        """Raw records behind an aggregate in a Superset dataset."""
        r = S.drill_through(int(dataset_id), _filters(filters_json), _names(columns) or None, int(limit))
        return _env(data=r, summary=f"{r['row_count']} record(s)")

    @guarded
    def superset_run_sql(ctx: ToolContext, database_id: int, sql: str, limit: int = 200) -> ToolOutput:
        """Run ONE read-only SELECT/WITH query through Superset SQL Lab on a Superset database. Writes are rejected."""
        r = S.sql(int(database_id), sql, int(limit))
        return _env(data={**r, "rows": r["rows"][:PREVIEW]}, summary=f"{r['row_count']} row(s)")

    @guarded
    def superset_create_chart(ctx: ToolContext, name: str, dataset_id: int, viz_type: str, rows: str, values: str = "count",
                              filters_json: str = "", dashboard_id: int = 0) -> ToolOutput:
        """Create a saved Superset chart (viz_type e.g. echarts_timeseries_bar, pie, table, big_number_total) and
        optionally add it to a dashboard."""
        r = S.create_chart(name, int(dataset_id), viz_type, _names(rows), _values(values), _filters(filters_json),
                           int(dashboard_id) or None)
        return _env(data=r, summary=f"chart '{name}' created (id {r['id']})"
                    + (f"; it shows on dashboard {int(dashboard_id)} in Data Analytics > Superset" if int(dashboard_id) else ""))

    @guarded
    def superset_create_dashboard(ctx: ToolContext, title: str) -> ToolOutput:
        """Create an empty published Superset dashboard; add charts with superset_create_chart(dashboard_id=...)."""
        r = S.create_dashboard(title)
        return _env(data=r, summary=f"dashboard '{title}' created (id {r['id']}); the user can open it, rendered in FinKosh, "
                                    "under Data Analytics > Superset",
                    next_actions=[{"tool": "superset_create_chart", "why": f"add charts with dashboard_id={r['id']}"}])

    for fn, risk in ((superset_status, Risk.READ), (superset_catalog, Risk.READ), (superset_dataset_fields, Risk.READ),
                     (superset_query, Risk.READ), (superset_pivot, Risk.READ), (superset_compare, Risk.READ),
                     (superset_drill_through, Risk.READ), (superset_run_sql, Risk.READ),
                     (superset_create_chart, Risk.WORKSPACE_WRITE), (superset_create_dashboard, Risk.WORKSPACE_WRITE)):
        registry.register(fn, risk=risk)
