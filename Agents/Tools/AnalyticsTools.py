"""Agent tools for the Intelligent Data Analytics pipeline. Thin wrappers only: every call goes to the runtime that
the Webserver uses, so the agent and the portal share jobs, datasets and dashboards.

Rules (see README_INTELLIGENT_DATA_ANALYTICS.md section 6): ids not rows, one response envelope, errors carry a hint,
the tenant is bound at registration and is never a tool argument."""
from __future__ import annotations

import functools
import json
import re
from typing import Any, Dict, List, Optional

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry
from Application.DataAnalytics.contracts import Filter
from Application.DataAnalytics.errors import AnalyticsError

PREVIEW_ROWS = 20

ANALYTICS_TOOL_NAMES = (
    "describe_analytics", "list_analytics_datasets", "inspect_dataset_roles", "list_ingestion_jobs", "get_ingestion_job",
    "search_business_knowledge", "get_business_definition", "create_analysis_plan", "run_analysis", "ask_data_question",
    "ask_dashboard", "list_analytics_dashboards", "get_analytics_dashboard", "get_widget_data",
        "save_report", "list_reports", "read_report", "get_analysis_narrative", "build_visualization", "add_dashboard_widget", "remove_dashboard_widget", "explore_pivot", "compare_segments", "drill_through_rows",
)


def envelope(ok: bool = True, status: str = "done", data: Any = None, summary: str = "", warnings: Optional[List[str]] = None,
             next_actions: Optional[List[Dict[str, str]]] = None, error: Optional[Dict[str, Any]] = None) -> ToolOutput:
    body = {"ok": ok, "status": status, "data": data if data is not None else {}, "summary": summary,
            "warnings": warnings or [], "next_actions": next_actions or [], "error": error}
    return ToolOutput(json.dumps(body, ensure_ascii=False, default=str), is_error=not ok, data=body)


def _fail(exc: AnalyticsError) -> ToolOutput:
    return envelope(False, "failed", summary=exc.message, error=exc.as_dict())


_OP_ALIASES = {
    "=": "eq", "==": "eq", "is": "eq", "equals": "eq", "equal": "eq",
    "!=": "neq", "<>": "neq", "ne": "neq", "not": "neq", "is not": "neq", "not_eq": "neq", "not equal": "neq",
    ">": "gt", ">=": "gte", "<": "lt", "<=": "lte", "ge": "gte", "le": "lte",
    "like": "contains", "ilike": "contains", "includes": "contains",
    "in": "in", "between": "between",
}
_FIELD_KEYS = ("field", "column", "col", "name", "dimension", "key")


def parse_filters(raw: Any) -> List[Filter]:
    """Filters as the agent tends to write them, not only the exact contract: `column`/`name` for `field`, SQL
    operators (=, !=, <>, >=, LIKE), `values` for `value`, a single object instead of a list, or "col = value"
    strings. Raises ValueError with the accepted shape when an item cannot be read."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return []
    data = json.loads(raw) if isinstance(raw, str) else raw
    if isinstance(data, dict):
        data = [data]
    out: List[Filter] = []
    for item in data or []:
        if isinstance(item, str):
            m = re.match(r"\s*([\w .]+?)\s*(>=|<=|!=|<>|==|=|>|<)\s*(.+?)\s*$", item)
            if not m:
                raise ValueError(f"cannot read filter {item!r}")
            item = {"field": m.group(1), "op": m.group(2), "value": m.group(3).strip("'\"")}
        if not isinstance(item, dict):
            raise ValueError(f"cannot read filter {item!r}")
        fld = next((item[k] for k in _FIELD_KEYS if item.get(k)), None)
        if not fld:
            raise ValueError(f"filter {item!r} has no field; use {{\"field\": ..., \"op\": ..., \"value\": ...}}")
        op = str(item.get("op") or item.get("operator") or "eq").strip().lower()
        op = _OP_ALIASES.get(op, op)
        value = item.get("value", item.get("values"))
        if op == "neq" and isinstance(value, (list, tuple)):
            raise ValueError("'not in' is not supported; use one neq filter per value")
        if op == "eq" and isinstance(value, (list, tuple)):
            op = "in"
        out.append(Filter(field=str(fld).strip().lower(), op=op, value=value))
    return out


def _filter_dicts(raw: Any) -> List[Dict[str, Any]]:
    return [f.model_dump() for f in parse_filters(raw)]


def _names(raw: str) -> Optional[List[str]]:
    items = [p.strip() for p in (raw or "").split(",") if p.strip()]
    return items or None


def register_analytics_tools(registry: ToolRegistry, runtime: Any, tenant: str) -> None:
    A, K, J = runtime.analytics, runtime.knowledge, runtime.jobs

    def describe_analytics(ctx: ToolContext) -> ToolOutput:
        """Capabilities: analysis methods, limits, modes and the standard workflow. Call first if unsure what is possible."""
        cap = A.capabilities()
        cap["workflow"] = ["list_analytics_datasets", "inspect_dataset_roles", "run_analysis", "get_analytics_dashboard", "ask_dashboard"]
        return envelope(data=cap, summary=f"{len(cap['methods'])} analysis methods available",
                        next_actions=[{"tool": "list_analytics_datasets", "why": "see what data can be analysed"}])

    def list_analytics_datasets(ctx: ToolContext, query: str = "", limit: int = 40) -> ToolOutput:
        """List queryable datasets (name, dataset_id, rows, version, source file) for this workspace.

        query: optional words to match in the name, description or source file (e.g. "crilc exposure"); every word must
               match. Use it instead of paging through a long list. Either `name` or `dataset_id` works in other tools.
        limit: max datasets returned (1-200, default 40).
        """
        ds = A.list_datasets(tenant)
        if not ds:
            return envelope(data={"datasets": []}, summary="no datasets yet", warnings=["upload a file in the Intelligent Data Analytics tab"])
        total = len(ds)
        words = [w for w in (query or "").lower().split() if w]
        if words:
            hay = lambda d: " ".join(str(d.get(k) or "") for k in ("name", "dataset_id", "description", "source_file")).lower()
            ds = [d for d in ds if all(w in hay(d) for w in words)]
        n = max(1, min(int(limit or 40), 200))
        shown = ds[:n]
        warn = [f"showing {len(shown)} of {len(ds)} match(es); narrow with query"] if len(ds) > n else []
        return envelope(data={"datasets": shown, "total": total, "matched": len(ds)},
                        summary=f"{len(ds)} of {total} dataset(s)" + (f" match '{query}'" if words else ""), warnings=warn,
                        next_actions=[{"tool": "inspect_dataset_roles", "why": "see measures, dimensions and time columns"},
                                      {"tool": "run_analysis", "why": "analyse everything and build a dashboard"}])

    def inspect_dataset_roles(ctx: ToolContext, dataset: str) -> ToolOutput:
        """Profile a dataset: each column's inferred role (measure, dimension, time, id, text), nulls and distinct counts.

        dataset: dataset name or dataset_id from list_analytics_datasets.
        """
        try:
            p = A.profile(tenant, dataset)
        except AnalyticsError as exc:
            return _fail(exc)
        cols = [{"name": c.name, "type": c.dtype, "role": c.role.value, "null_pct": c.null_pct, "distinct": c.distinct,
                 "status": c.semantic_status} for c in p.columns]
        return envelope(data={"dataset": p.dataset, "rows": p.rows, "time_column": p.time_column, "columns": cols, "quality": p.quality},
                        summary=f"{p.rows:,} rows; {len(p.measures)} measures, {len(p.dimensions)} dimensions, {len(p.times)} time column(s)",
                        warnings=["roles are inferred from names and data, not confirmed"],
                        next_actions=[{"tool": "run_analysis", "why": "analyse this dataset"}])

    def list_ingestion_jobs(ctx: ToolContext) -> ToolOutput:
        """Recent upload jobs with status (running, done, needs_review, failed) and the datasets they produced."""
        jobs = [{k: j[k] for k in ("job_id", "filename", "status", "stage", "progress", "datasets", "error")} for j in J.list(tenant, 15)]
        return envelope(data={"jobs": jobs}, summary=f"{len(jobs)} job(s)")

    def get_ingestion_job(ctx: ToolContext, job_id: str) -> ToolOutput:
        """Stage-by-stage status of one upload job.

        job_id: id from list_ingestion_jobs.
        """
        job = J.get(tenant, job_id)
        if job is None:
            return envelope(False, "failed", summary="unknown job", error={"code": "UNKNOWN_JOB", "message": job_id, "hint": "use list_ingestion_jobs"})
        return envelope(status=job["status"], data=job, summary=f"{job['filename']}: {job['status']} at {job['stage']}")

    def search_business_knowledge(ctx: ToolContext, query: str, top_k: int = 5) -> ToolOutput:
        """Search uploaded documents and dataset descriptions; returns text with file and page citations.

        query: what to look for.
        top_k: number of results (1-10).
        """
        hits = K.search(tenant, query, top_k=max(1, min(top_k, 10)))
        return envelope(data={"hits": [{"text": h["text"], "score": h["score"], "citation": h["citation"]} for h in hits]},
                        summary=f"{len(hits)} match(es)")

    def get_business_definition(ctx: ToolContext, term: str) -> ToolOutput:
        """Definition of a business term: approved metric, document text and matching columns, with a confirmed/inferred status.

        term: the word or phrase, for example 'overdue' or 'net revenue'.
        """
        d = K.get_definition(tenant, term)
        return envelope(status="done" if d["found"] else "done", data=d, summary=f"definition status: {d['status']}",
                        warnings=[] if d["status"] == "confirmed" else ["not a confirmed definition"])

    def create_analysis_plan(ctx: ToolContext, question: str = "", datasets: str = "") -> ToolOutput:
        """Preview the investigations the engine would run (no queries executed). Empty question = broad plan.

        question: optional question; names of real columns improve relevance.
        datasets: optional comma-separated dataset names; empty = all.
        """
        try:
            profiles = A.discover(tenant, _names(datasets))
            plan = A.plan(profiles, question, "ask" if question.strip() else "auto")
        except AnalyticsError as exc:
            return _fail(exc)
        return envelope(data={"plan_id": plan.plan_id, "investigations": [{"id": i.id, "method": i.method, "question": i.question} for i in plan.investigations],
                              "not_applicable": plan.skipped},
                        summary=f"{len(plan.investigations)} investigations planned", next_actions=[{"tool": "run_analysis", "why": "execute the plan"}])

    def run_analysis(ctx: ToolContext, question: str = "", datasets: str = "", title: str = "") -> ToolOutput:
        """Run the full analysis (profile, plan, governed queries, statistics, evidence checks, insights) and save a dashboard.

        question: a specific question, or empty to analyse everything.
        datasets: optional comma-separated dataset names; empty = all.
        title: optional dashboard title.
        """
        try:
            out = runtime.run_sync(tenant, _names(datasets), question, "ask" if question.strip() else "auto", title)
        except AnalyticsError as exc:
            return _fail(exc)
        top = [{"id": i["id"], "title": i["title"], "narrative": i["narrative"], "score": round(i["score"], 2),
                "limitations": i["limitations"], "evidence": {k: v for k, v in i["evidence"].items() if k in ("query_id", "sample_size")}}
               for i in out["insights"][:6]]
        return envelope(data={"dashboard_id": out["dashboard_id"], "version": out["version"], "widgets": out["widgets"], "top_insights": top,
                              "not_run": out["not_run"]},
                        summary=f"dashboard {out['dashboard_id']} built with {out['widgets']} widgets and {len(out['insights'])} insights",
                        next_actions=[{"tool": "ask_dashboard", "why": "drill into a finding"}, {"tool": "get_widget_data", "why": "verify a chart's numbers"}])

    def ask_data_question(ctx: ToolContext, question: str, datasets: str = "") -> ToolOutput:
        """Answer one data question with a single governed query and a recommended chart (no dashboard).

        Use for a quick, specific question ("what is the average interest rate by region?"). For a broad study or a
        saved dashboard, use run_analysis instead. If the question does not map to one metric, this returns
        answered=false and you should call run_analysis.

        question: the question, naming real columns where possible.
        datasets: optional comma-separated dataset names; empty = all.
        """
        try:
            out = A.ask_data(tenant, question, _names(datasets))
        except AnalyticsError as exc:
            return _fail(exc)
        if not out.get("answered"):
            return envelope(data=out, summary="no single-metric answer; run a full analysis",
                            next_actions=[{"tool": "run_analysis", "why": "the question needs multidimensional analysis"}])
        return envelope(data={k: out[k] for k in ("engine", "compiled_by", "semantic_sql", "rationale", "sql", "confidence", "warnings", "query_id",
                                                   "columns", "rows", "row_count", "truncated", "chart")},
                        summary=f"{out['rationale']} ({out['row_count']} rows, {out['chart']['type']} chart)",
                        warnings=out.get("warnings", []))

    def ask_dashboard(ctx: ToolContext, dashboard_id: str, question: str) -> ToolOutput:
        """Follow-up question on an existing dashboard; new findings are appended as a new dashboard version.

        dashboard_id: id from run_analysis or list_analytics_dashboards.
        question: the follow-up, ideally naming columns.
        """
        try:
            res = A.ask(tenant, dashboard_id, question)
        except AnalyticsError as exc:
            return _fail(exc)
        ins = [{"title": i["title"], "narrative": i["narrative"], "limitations": i["limitations"]} for i in res["insights"][:5]]
        return envelope(data={**{k: res[k] for k in ("dashboard_id", "version", "added_widgets", "not_run")}, "insights": ins},
                        summary=f"{res['added_widgets']} widget(s) added as v{res['version']}")

    def list_analytics_dashboards(ctx: ToolContext) -> ToolOutput:
        """Saved dashboards in this workspace."""
        d = A.list_dashboards(tenant)
        return envelope(data={"dashboards": d}, summary=f"{len(d)} dashboard(s)")

    def get_analytics_dashboard(ctx: ToolContext, dashboard_id: str) -> ToolOutput:
        """Dashboard summary: widgets (id, type, title), insights and global filters. No data rows.

        dashboard_id: id from list_analytics_dashboards.
        """
        try:
            s = A.get_dashboard(tenant, dashboard_id)
        except AnalyticsError as exc:
            return _fail(exc)
        return envelope(data={"dashboard_id": s.dashboard_id, "version": s.version, "title": s.title, "datasets": s.dataset_refs,
                              "widgets": [{"id": w.id, "type": w.type, "chart": w.chart_type, "title": w.title} for w in s.widgets],
                              "insights": [{"id": i.id, "title": i.title, "narrative": i.narrative} for i in s.insights],
                              "filters": [{"field": f.field, "type": f.type} for f in s.global_filters]},
                        summary=f"{s.title} (v{s.version}): {len(s.widgets)} widgets")

    def get_widget_data(ctx: ToolContext, dashboard_id: str, widget_id: str, filters_json: str = "") -> ToolOutput:
        """Preview (max 20 rows) of one widget's data, optionally under filters.

        dashboard_id: dashboard id.
        widget_id: widget id from get_analytics_dashboard.
        filters_json: optional JSON list like [{"field":"region","op":"eq","value":"West"}].
        """
        try:
            fl = parse_filters(filters_json)
            res = A.widget_data(tenant, dashboard_id, widget_id, fl)
        except (AnalyticsError,) as exc:
            return _fail(exc)
        except (ValueError, TypeError) as exc:
            return envelope(False, "failed", summary="bad filters_json", error={"code": "BAD_FILTERS", "message": str(exc), "hint": "use a JSON list of {field, op, value}"})
        return envelope(data={"query_id": res["query_id"], "columns": res["columns"], "preview": res["rows"][:PREVIEW_ROWS],
                              "row_count": res["row_count"], "truncated": res["truncated"], "applied_filters": res["applied_filters"],
                              "skipped_filters": res["skipped_filters"]}, summary=f"{res['row_count']} row(s); showing {min(PREVIEW_ROWS, len(res['rows']))}")

    def build_visualization(ctx: ToolContext, question: str, dashboard_id: str = "", chart_type: str = "",
                            datasets: str = "", title: str = "") -> ToolOutput:
        """Build a chart from a plain-language request: WrenAI plans the semantic SQL, the governed engine runs it,
        and the chart type is chosen from the result shape (ECharts draws it in the app). Optionally pins it to a dashboard.

        Prefer this over add_dashboard_widget whenever the user describes what they want to SEE ("revenue by region as a donut",
        "monthly trend of overdue amount", "top 10 borrowers"). If answered=false, call run_analysis instead.

        question: what to visualise, naming real columns where possible.
        dashboard_id: pin the chart to this dashboard (saved as a new version); empty = just preview.
        chart_type: optional override: bar, hbar, stackedbar, line, area, donut, treemap, funnel, radar, scatter, gauge, heatmap, histogram, kpi, table. Empty = automatic.
        datasets: optional comma-separated dataset names; empty = all.
        title: optional widget title.
        """
        try:
            out = A.build_visualization(tenant, question, _names(datasets), chart_type, dashboard_id, title)
        except AnalyticsError as exc:
            return _fail(exc)
        if not out.get("built"):
            return envelope(data=out, summary="the question did not map to one query; run a full analysis",
                            next_actions=[{"tool": "run_analysis", "why": "multi-dimensional question"}])
        where = f" and pinned to {out['pinned']['dashboard_id']} as v{out['pinned']['version']}" if out["pinned"] else ""
        return envelope(data={k: out[k] for k in ("engine", "compiled_by", "semantic_sql", "rationale", "sql", "confidence", "chart_type", "auto_chart_type", "columns",
                                                  "rows", "row_count", "truncated", "pinned")},
                        summary=f"{out['chart_type']} chart via {out['engine']} ({out['row_count']} rows){where}", warnings=out["warnings"])
    def explore_pivot(ctx: ToolContext, dataset: str, rows: str, values: str = "count", columns: str = "",
                      filters_json: str = "", top_columns: int = 12) -> ToolOutput:
        """Pivot any dataset like a spreadsheet pivot table: row fields x an optional column field x measures, with row,
        column and grand totals. Use it to slice, compare and dig into data by ANY field combination.

        dataset: dataset name (inspect_dataset_roles shows its fields).
        rows: comma-separated row fields; add ':month' (day/week/month/quarter/year) to a date field, e.g. "region,sanction_date:year".
        values: comma-separated measures as agg:column, e.g. "sum:amount,avg:interest_rate"; "count" counts rows.
        columns: optional single column field (e.g. "loan_type" or "sanction_date:quarter").
        filters_json: optional JSON list like [{"field":"region","op":"eq","value":"West"}].
        top_columns: how many column values to keep (others are listed as dropped).
        """
        def field(tok: str) -> Dict[str, Any]:
            col, _, grain = tok.strip().partition(":")
            return {"column": col.strip(), "grain": grain.strip() or None}

        def value(tok: str) -> Dict[str, Any]:
            agg, _, col = tok.strip().partition(":")
            return {"agg": agg.strip().lower() or "sum", "column": col.strip()}

        try:
            fl = parse_filters(filters_json)
            out = A.pivot(tenant, dataset, [field(t) for t in rows.split(",") if t.strip()],
                          field(columns) if columns.strip() else None, [value(t) for t in values.split(",") if t.strip()],
                          fl, max(1, min(int(top_columns or 12), 50)))
        except AnalyticsError as exc:
            return _fail(exc)
        except (ValueError, TypeError) as exc:
            return envelope(False, "failed", summary="bad pivot request",
                            error={"code": "BAD_PIVOT", "message": str(exc)[:300], "hint": "rows='field[:grain],...' values='agg:column,...'"})
        preview = [{"keys": m["keys"], "cells": m["cells"], "total": m["total"]} for m in out["matrix"][:PREVIEW_ROWS]]
        return envelope(data={k: out[k] for k in ("query_id", "engine", "row_fields", "column_field", "measures", "column_values",
                                                  "dropped_column_values", "column_totals", "grand_total", "matrix_rows")}
                        | {"matrix_preview": preview},
                        summary=f"pivot of {out['matrix_rows']} row group(s) x {len(out['column_values'])} column(s), "
                                f"grand total {out['grand_total']:,.2f} ({out['engine']})",
                        next_actions=[{"tool": "add_dashboard_widget", "why": "pin this view to a dashboard"},
                                      {"tool": "compare_segments", "why": "compare two segments on this measure"}])

    def drill_through_rows(ctx: ToolContext, dataset: str, filters_json: str = "", columns: str = "", limit: int = 20) -> ToolOutput:
        """Drill-through: the raw records behind an aggregate (e.g. the loans in the West / NPA cell of a pivot).
        Use after explore_pivot to show or verify which records make up a number.

        dataset: dataset name.
        filters_json: JSON list of filters that define the slice, e.g. [{"field":"region","op":"eq","value":"West"}].
            op: eq, neq, in, between, gt, gte, lt, lte, contains (SQL forms =, !=, <>, >=, LIKE are accepted too).
        columns: optional comma-separated columns to return (default: all).
        limit: rows to return (1-50).
        """
        hint = ('filters_json: [{"field": "<column>", "op": "eq|neq|in|between|gt|gte|lt|lte|contains", "value": ...}]; '
                "call inspect_dataset_roles for the column names")
        try:
            fl = parse_filters(filters_json)
            out = A.drill(tenant, dataset, [], [], fl, max(1, min(int(limit or 20), 50)))
            if columns.strip():
                keep = [c.strip().lower() for c in columns.split(",") if c.strip()]
                ix = [out["columns"].index(c) for c in keep if c in out["columns"]]
                if not ix:
                    return envelope(False, "failed", summary="none of the requested columns exist",
                                    error={"code": "UNKNOWN_COLUMN", "message": columns[:200],
                                           "hint": f"valid columns: {', '.join(out['columns'][:40])}"})
                out["columns"] = [out["columns"][i] for i in ix]
                out["rows"] = [[r[i] for i in ix] for r in out["rows"]]
        except AnalyticsError as exc:
            return _fail(exc)
        except (ValueError, TypeError) as exc:
            return envelope(False, "failed", summary="bad drill request",
                            error={"code": "BAD_DRILL", "message": str(exc)[:300], "hint": hint})
        return envelope(data=out, summary=f"{out['row_count']} record(s){' (capped)' if out['truncated'] else ''}")

    def compare_segments(ctx: ToolContext, dataset: str, measure: str, segment_a_filters_json: str, segment_b_filters_json: str,
                         by: str = "", label_a: str = "A", label_b: str = "B") -> ToolOutput:
        """Compare one measure between two segments of a dataset (e.g. this year vs last year, West vs East, NPA vs
        Standard), optionally broken down by a field, with the delta and % change per key.

        dataset: dataset name.
        measure: agg:column, e.g. "sum:actual_pos" or "count".
        segment_a_filters_json: JSON list of filters for segment A, e.g. [{"field":"region","op":"eq","value":"West"}].
        segment_b_filters_json: JSON list of filters for segment B.
        by: optional breakdown field, e.g. "sector" or "sanction_date:year".
        label_a: display label for A. label_b: display label for B.
        """
        try:
            agg, _, col = measure.partition(":")
            bcol, _, grain = by.partition(":")
            out = A.compare(tenant, dataset, {"agg": agg.strip() or "sum", "column": col.strip()},
                            {"column": bcol.strip(), "grain": grain.strip() or None} if bcol.strip() else None,
                            {"label": label_a, "filters": _filter_dicts(segment_a_filters_json)},
                            {"label": label_b, "filters": _filter_dicts(segment_b_filters_json)})
        except AnalyticsError as exc:
            return _fail(exc)
        except (ValueError, TypeError) as exc:
            return envelope(False, "failed", summary="bad compare request",
                            error={"code": "BAD_COMPARE", "message": str(exc)[:300], "hint": "filters must be JSON lists of {field, op, value}"})
        pct = f"{out['pct_change']:+.1f}%" if out["pct_change"] is not None else "n/a"
        return envelope(data={**out, "rows": out["rows"][:PREVIEW_ROWS]},
                        summary=f"{out['a']['label']} {out['a']['total']:,.2f} vs {out['b']['label']} {out['b']['total']:,.2f} ({pct})")

    def add_dashboard_widget(ctx: ToolContext, dashboard_id: str, title: str, dataset: str, measures_json: str,
                             dimensions_json: str = "", chart_type: str = "bar", filters_json: str = "",
                             order_by: str = "", limit: int = 20) -> ToolOutput:
        """Add a custom chart, KPI or table to a dashboard from a structured query (saved as a new dashboard version).

        Use inspect_dataset_roles first so every column name is real. The query is validated and run through the
        governed engine; unknown columns or bad aggregations are rejected with a hint.

        dashboard_id: dashboard to extend.
        title: widget title shown to the user.
        dataset: dataset name.
        measures_json: JSON list like [{"agg":"sum","column":"amount","alias":"total_amount"}]. agg: sum, avg, min, max, count, count_distinct, median.
        dimensions_json: optional JSON list like [{"column":"region"}] or [{"column":"order_date","grain":"month"}].
        chart_type: bar, hbar, stackedbar, line, area, donut, treemap, funnel, radar, scatter, gauge, table or kpi. Pick by data shape: category + one measure = bar/donut/treemap; several measures or a second category = stackedbar/radar; time = line/area; two numeric measures = scatter; a single value = kpi/gauge. For stackedbar with a second category, list both dimensions and one measure.
        filters_json: optional JSON list like [{"field":"region","op":"eq","value":"West"}].
        order_by: optional output column to sort by (descending).
        limit: max rows (1-200).
        """
        try:
            spec = {"dataset": dataset.strip().lower(), "measures": json.loads(measures_json),
                    "dimensions": json.loads(dimensions_json) if dimensions_json.strip() else [],
                    "filters": _filter_dicts(filters_json),
                    "order_by": [{"by": order_by.strip(), "dir": "desc"}] if order_by.strip() else [],
                    "limit": max(1, min(int(limit or 20), 200))}
            res = A.add_widget(tenant, dashboard_id, title, spec, chart_type)
        except AnalyticsError as exc:
            return _fail(exc)
        except (ValueError, TypeError) as exc:
            return envelope(False, "failed", summary="bad widget definition",
                            error={"code": "BAD_WIDGET", "message": str(exc)[:300],
                                   "hint": "measures_json must be a JSON list of {agg, column, alias}"})
        return envelope(data=res, summary=f"widget {res['widget_id']} added as v{res['version']} ({res['rows']} rows)",
                        next_actions=[{"tool": "get_widget_data", "why": "verify the new widget's numbers"}])

    def remove_dashboard_widget(ctx: ToolContext, dashboard_id: str, widget_id: str) -> ToolOutput:
        """Remove one widget from a dashboard (saved as a new version).

        dashboard_id: dashboard id.
        widget_id: id from get_analytics_dashboard.
        """
        try:
            res = A.remove_widget(tenant, dashboard_id, widget_id)
        except AnalyticsError as exc:
            return _fail(exc)
        return envelope(data=res, summary=f"widget removed; dashboard is now v{res['version']}")

    def save_report(ctx: ToolContext, title: str, summary_markdown: str, kind: str = "note", datasets: str = "",
                    dashboard_id: str = "", insights_json: str = "") -> ToolOutput:
        """Save a finished piece of analysis into the Reports folder tree so the user can open it later.

        title: short report title.
        summary_markdown: the narrative. Only include numbers you got from tools in this conversation.
        kind: analysis, pivot, comparison, forecast, anomaly, dataset_profile or note.
        datasets: optional comma-separated dataset names the report is about (also picks the folder).
        dashboard_id: optional dashboard this report belongs to.
        insights_json: optional JSON list of findings, each with title and narrative.
        """
        try:
            items = json.loads(insights_json) if insights_json.strip() else []
            if not isinstance(items, list):
                raise ValueError("insights_json must be a JSON list")
        except ValueError as exc:
            return envelope(False, "failed", summary=f"bad insights_json: {exc}",
                            error={"code": "BAD_ARGUMENT", "message": str(exc), "hint": "pass a JSON list of {title, narrative}"})
        names = _names(datasets) or []
        rep = A.reports.save(tenant, kind, title, summary_markdown, insights=items, datasets=names, dashboard_id=dashboard_id,
                             source=names[0] if names else "", created_by="agent")
        return envelope(data=rep, summary=f"saved report {rep['report_id']} in reports/{rep['path']}",
                        next_actions=[{"tool": "list_reports", "why": "see the saved reports"}])

    def list_reports(ctx: ToolContext, kind: str = "", query: str = "", limit: int = 20) -> ToolOutput:
        """List saved reports, newest first.

        kind: optional filter (analysis, pivot, comparison, forecast, anomaly, dataset_profile, export, note).
        query: optional words to match in the title, folder or dataset names.
        limit: max reports (1-100, default 20).
        """
        reps = A.reports.list(tenant, kind, query, max(1, min(int(limit), 100)))
        return envelope(data={"reports": reps}, summary=f"{len(reps)} report(s)",
                        next_actions=[{"tool": "read_report", "why": "open one report by report_id"}] if reps else [])

    def get_analysis_narrative(ctx: ToolContext, report_id: str = "") -> ToolOutput:
        """The analyst write-up of an analysis: headline, executive summary, key findings, outlook (what to watch /
        forecasts that the data supports), risks, recommended actions, data gaps and follow-up questions. Every
        number in it was checked against the engine's results. Use it to answer "what are the insights" after
        run_analysis; quote it rather than re-deriving numbers.

        report_id: optional; default is the latest analysis report.
        """
        rid = report_id
        if not rid:
            latest = A.reports.list(tenant, "analysis", "", 1)
            if not latest:
                return envelope(False, "failed", summary="no analysis yet",
                                error={"code": "NO_ANALYSIS", "message": "no analysis report", "hint": "call run_analysis first"})
            rid = latest[0]["report_id"]
        rep = A.reports.get(tenant, rid)
        if rep is None:
            return envelope(False, "failed", summary="report not found",
                            error={"code": "REPORT_NOT_FOUND", "message": rid, "hint": "call list_reports"})
        n = rep.get("narrative")
        if not n:
            return envelope(status="needs_review", data={"report_id": rid, "summary_md": rep["summary_md"][:4000]},
                            summary="this report has no write-up; run_analysis again to get one")
        return envelope(data={"report_id": rid, "title": rep["title"], "dashboard_id": rep["dashboard_id"], **n},
                        summary=n.get("headline", "")[:200],
                        next_actions=[{"tool": "ask_dashboard", "why": "dig into one finding"}])

    def read_report(ctx: ToolContext, report_id: str) -> ToolOutput:
        """Read one saved report: its markdown summary and findings (no raw data rows).

        report_id: id from list_reports (rep_...).
        """
        rep = A.reports.get(tenant, report_id)
        if rep is None:
            return envelope(False, "failed", summary="report not found",
                            error={"code": "REPORT_NOT_FOUND", "message": f"no report {report_id}", "hint": "call list_reports"})
        return envelope(data=rep, summary=f"{rep['title']} ({rep['kind']}, {len(rep['insights'])} findings)")

    def _resolve(value: Any) -> Any:
        """Accept a dataset_id (ds_...) wherever a dataset name is expected; the service works with names."""
        if not isinstance(value, str):
            return value
        out = []
        for part in value.split(","):
            p = part.strip()
            if p.lower().startswith("ds_"):
                try:
                    d = A.engine.catalog.get_dataset_by_id(tenant, p)
                    p = d["name"] if d else p
                except Exception:  # noqa: BLE001 - unknown id: let the service report it with its hint
                    pass
            out.append(p)
        return ",".join(out) if "," in value else (out[0] if out else value)

    def _ids_ok(fn):
        @functools.wraps(fn)
        def run(ctx: ToolContext, *a, **kw) -> ToolOutput:
            for key in ("dataset", "datasets"):
                if key in kw:
                    kw[key] = _resolve(kw[key])
            return fn(ctx, *a, **kw)
        return run

    for fn, risk in ((save_report, Risk.WORKSPACE_WRITE), (list_reports, Risk.READ), (read_report, Risk.READ),
                     (get_analysis_narrative, Risk.READ), (explore_pivot, Risk.READ), (compare_segments, Risk.READ), (drill_through_rows, Risk.READ), (build_visualization, Risk.WORKSPACE_WRITE), (add_dashboard_widget, Risk.WORKSPACE_WRITE), (remove_dashboard_widget, Risk.WORKSPACE_WRITE),
                     (describe_analytics, Risk.READ), (list_analytics_datasets, Risk.READ), (inspect_dataset_roles, Risk.READ),
                     (list_ingestion_jobs, Risk.READ), (get_ingestion_job, Risk.READ), (search_business_knowledge, Risk.READ),
                     (get_business_definition, Risk.READ), (create_analysis_plan, Risk.READ), (run_analysis, Risk.WORKSPACE_WRITE),
                     (ask_data_question, Risk.READ), (ask_dashboard, Risk.WORKSPACE_WRITE), (list_analytics_dashboards, Risk.READ),
                     (get_analytics_dashboard, Risk.READ), (get_widget_data, Risk.READ)):
        registry.register(_ids_ok(fn), risk=risk)
