"""Data Intelligence tools: catalog lookup, governed SQL over Parquet, dashboards, relationship proposals.

The tenant is bound when the tools are registered; the model can never choose or change it.
Approving a relationship is NOT a tool: it is a human action on DataEngine.relationships.approve().
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from Agents.DataEngine.Analytics.engine import SqlRejected
from Agents.DataEngine.engine import DataEngine
from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry

LLM_ROW_CAP = 200


def _ok(payload: Any) -> ToolOutput:
    return ToolOutput(json.dumps(payload, ensure_ascii=False, default=str), data=payload)


def _err(msg: str) -> ToolOutput:
    return ToolOutput(f"Error: {msg}", is_error=True)


def _result_view(res: dict, max_rows: int = LLM_ROW_CAP) -> dict:
    rows = res["rows"][:max_rows]
    return {"query_id": res["query_id"], "columns": res["columns"], "rows": rows, "row_count": len(rows),
            "total_rows_available": res["row_count"],
            "truncated": res["truncated"] or res["row_count"] > len(rows),
            "hint": "Use query_id in create_dashboard widgets. Aggregate in SQL instead of fetching many rows."}


def chart_visual(chart: dict, title: str, columns: list, rows: list) -> dict:
    """The chat/dashboard visual for one AVA chart: a GPT-Vis block plus the underlying table."""
    import uuid
    recs = [dict(zip(columns, r)) for r in rows[:50]]
    blocks = [{"type": "gpt_vis", "chart_type": chart.get("chartType"), "config": chart.get("config"),
               "engine": chart.get("engine"), "width": "full"}]
    if recs:
        blocks.append({"type": "table", "title": "Data", "columns": list(columns), "rows": recs, "width": "full"})
    return {"id": f"viz_{uuid.uuid4().hex[:10]}", "chart_type": "dashboard", "title": title[:120] or "Chart",
            "subtitle": f"{chart.get('chartType') or 'chart'} · {'AVA' if chart.get('engine') == 'ava' else 'auto'}",
            "blocks": blocks}


DEFAULT_INBOX = Path(__file__).resolve().parents[3] / "Data"
INBOX_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".xlsb", ".csv", ".tsv", ".docx", ".json", ".md", ".txt", ".pdf",
                  ".png", ".jpg", ".jpeg"}


def inbox_roots(inbox_dir: Any = None) -> list:
    raw = inbox_dir or os.environ.get("DATA_INBOX_DIR") or DEFAULT_INBOX
    items = raw if isinstance(raw, (list, tuple)) else str(raw).split(os.pathsep)
    return [Path(p).resolve() for p in items if str(p).strip()]


def resolve_inbox_file(name: str, roots: list) -> Path:
    """A file inside an allowed root. Rejects traversal, absolute paths elsewhere and symlink escapes."""
    raw = Path(str(name or "").strip().strip('"'))
    if not str(raw):
        raise ValueError("path is required")
    for root in roots:
        cand = (raw if raw.is_absolute() else root / raw).resolve()
        if cand.is_file() and (cand == root or root in cand.parents):
            return cand
    raise ValueError("file not found in the data inbox (use list_data_files for valid names)")


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}"
    return str(v)


def _write_html_report(out_dir: Path, title: str, blocks: list, charts: list) -> str:
    """Self-contained report page (charts drawn offline with the local GPT-Vis bundle)."""
    import html as _h
    import shutil

    out_dir.mkdir(parents=True, exist_ok=True)
    src = (Path(__file__).resolve().parents[2] / "Frontend" / "node_modules" / "@antv" / "gpt-vis" / "dist" / "umd"
           / "index.min.js")
    if src.exists():
        shutil.copyfile(src, out_dir / "gpt-vis.min.js")
    body, ci = [], 0
    for b in blocks:
        t = b.get("type")
        if t == "markdown":
            body.append(f"<div class='md'>{_h.escape(b['text']).replace(chr(10), '<br>')}</div>")
        elif t == "kpi":
            body.append(f"<div class='kpi'><small>{_h.escape(b['label'])}</small><b>{_h.escape(b['value'])}</b>"
                        f"<i>{_h.escape(b.get('hint', ''))}</i></div>")
        elif t == "table" and b.get("columns"):
            head = "".join(f"<th>{_h.escape(str(c))}</th>" for c in b["columns"])
            rows = "".join("<tr>" + "".join(f"<td>{_h.escape(_fmt(r.get(c, '')))}</td>" for c in b["columns"]) + "</tr>"
                           for r in b["rows"])
            body.append(f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>")
        elif t == "gpt_vis":
            body.append(f"<div class='chart' id='c{ci}'></div>")
            ci += 1
    page = ("<!doctype html><html><head><meta charset='utf-8'><title>%s</title><style>body{font-family:system-ui;"
            "max-width:1000px;margin:24px auto;color:#111}.kpi{display:inline-block;margin:8px 24px 8px 0}"
            ".kpi b{display:block;font-size:26px}.chart{height:340px;margin:12px 0}table{border-collapse:collapse;"
            "font-size:13px;margin:12px 0}td,th{border:1px solid #ddd;padding:4px 8px}</style>"
            "<script src='gpt-vis.min.js'></script></head><body><h1>%s</h1>%s<script>const charts=%s;"
            "charts.forEach((c,i)=>{try{const G=window.GPTVis.GPTVis||window.GPTVis;const el=document.getElementById('c'+i);"
            "new G({container:el,width:el.clientWidth||900,height:330,locale:'en-US'}).render(c.config)}catch(e){}});"
            "</script></body></html>") % (_h.escape(title), _h.escape(title), "".join(body),
                                          json.dumps([c["config"] for c in charts], default=str).replace("</", "<\\/"))
    # charts[] above holds configs only, in block order
    p = out_dir / "report.html"
    p.write_text(page.replace("c.config", "c"), encoding="utf-8")
    return str(p)


def register_data_tools(registry: ToolRegistry, engine: DataEngine, tenant_id: str, web_fetcher: Any = None,
                        viz_collector: Any = None, inbox_dir: Any = None, marker: Any = None,
                        report_dir: Any = None, enable_files: bool = True) -> None:
    """``web_fetcher(url) -> (final_url, markdown)`` enables import_web_tables (needs internet.fetch_url).
    ``viz_collector`` (a list) receives the charts made by visualize_data so the chat UI can render them.
    ``inbox_dir``: folder(s) list_data_files / ingest_data_file may read (default: env DATA_INBOX_DIR or Data/).
    ``marker``: MarkerExtractor for PDFs and images. ``report_dir``: where compose_analysis_report writes HTML."""
    if not tenant_id or not str(tenant_id).strip():
        raise ValueError("tenant_id is required to register data tools")
    tid = str(tenant_id)
    roots = inbox_roots(inbox_dir)
    charted: dict = {}        # query_id -> AVA chart, so a report reuses charts already drawn (each costs an LLM call)

    def list_datasets(ctx: ToolContext, query: str = "", limit: int = 25) -> ToolOutput:
        """List the datasets (tables extracted from uploaded files) you can query: name, rows, columns, source.

        A large PDF can yield hundreds of tables, so pass `query` (e.g. "profit loss revenue" or a company name)
        to get the best matches first instead of the whole list.

        Args:
            query: Optional words to match against dataset names, columns, titles and source documents.
            limit: Maximum datasets to return (1-100, default 25).
        """
        rows = engine.list_datasets(tid)
        n = max(1, min(int(limit or 25), 100))
        words = [w for w in re.findall(r"[a-z0-9]{2,}", (query or "").lower())]
        if words:
            def score(d: dict) -> int:
                hay = " ".join(str(d.get(k) or "") for k in ("name", "description", "document_title")).lower()
                return sum(hay.count(w) for w in words)
            scored = sorted(((score(d), d) for d in rows), key=lambda x: -x[0])
            rows = [d for s, d in scored if s > 0] or [d for _, d in scored]
        compact = [{"name": d["name"], "rows": d["rows"], "description": str(d.get("description") or "")[:240],
                    **({"document": d["document_title"]} if d.get("document_title") else {})} for d in rows[:n]]
        return _ok({"datasets": compact, "total": len(engine.list_datasets(tid)) if words else len(rows),
                    "shown": len(compact),
                    "hint": "Use get_dataset_schema(name) before SQL. For figures you already have from a document, "
                            "execute_sql can chart them directly: SELECT * FROM (VALUES ('Revenue', 19769731), "
                            "('Expenses', 19374548)) AS t(item, amount)."})

    def search_columns(ctx: ToolContext, query: str) -> ToolOutput:
        """Find columns by business term. Matches column names, synonyms and descriptions across datasets.

        Args:
            query: Business words such as 'revenue' or 'customer city'.
        """
        return _ok({"matches": engine.semantic.search_columns(tid, query),
                    "metrics": [m for m in engine.semantic.metrics(tid)
                                if set(query.lower().split()) & set(m["name"].lower().split())]})

    def get_dataset_schema(ctx: ToolContext, dataset: str) -> ToolOutput:
        """Show columns, types, versions and lineage of one dataset. Call before writing SQL.

        Args:
            dataset: Dataset name from list_datasets.
        """
        try:
            return _ok(engine.dataset_schema(tid, dataset))
        except ValueError as e:
            return _err(str(e))

    def preview_dataset(ctx: ToolContext, dataset: str, rows: int = 10) -> ToolOutput:
        """Return the first rows of a dataset (max 100) to see real values.

        Args:
            dataset: Dataset name from list_datasets.
            rows: Number of rows (1-100).
        """
        try:
            return _ok(_result_view(engine.analytics.preview(tid, dataset, rows)))
        except SqlRejected as e:
            return _err(str(e))

    def execute_sql(ctx: ToolContext, sql: str) -> ToolOutput:
        """Run ONE read-only DuckDB SELECT over your datasets and get back a query_id plus the result rows.

        Use dataset names from list_datasets as table names and columns from get_dataset_schema. Aggregate in SQL.
        Joins across datasets only work when an approved relationship exists. Results are capped.
        To chart figures you already quoted from a document, select literal rows:
        SELECT * FROM (VALUES ('Purchases', 18353685), ('Other expenses', 550625)) AS t(item, amount)
        then pass the query_id to visualize_data.

        Args:
            sql: A single SELECT or WITH ... SELECT statement.
        """
        try:
            return _ok(_result_view(engine.analytics.execute(tid, sql)))
        except SqlRejected as e:
            return _err(str(e))

    def get_query_result(ctx: ToolContext, query_id: str, max_rows: int = 50) -> ToolOutput:
        """Fetch a previously executed result again by query_id.

        Args:
            query_id: Id returned by execute_sql.
            max_rows: Rows to return (1-200).
        """
        q = engine.catalog.get_query(tid, query_id)
        if q is None:
            return _err(f"unknown query_id {query_id!r}")
        n = max(1, min(int(max_rows), LLM_ROW_CAP))
        return _ok({"query_id": query_id, "sql": q["sql"], "columns": q["columns"], "rows": q["rows"][:n],
                    "row_count": q["row_count"], "truncated": q["truncated"]})

    def search_data_knowledge(ctx: ToolContext, query: str, top_k: int = 5) -> ToolOutput:
        """Search dataset descriptions, column descriptions and extracted document text (not raw table rows).

        Args:
            query: What you are looking for.
            top_k: Results to return (1-10).
        """
        return _ok({"results": engine.knowledge.search(tid, query, top_k=max(1, min(int(top_k), 10)))})

    def propose_relationships(ctx: ToolContext) -> ToolOutput:
        """Scan datasets for columns that look joinable (similar names and overlapping values).

        Proposals are NOT usable for joins until a human approves them.
        """
        return _ok({"proposed": engine.relationships.discover(tid),
                    "note": "A human must approve a relationship before SQL can join across these datasets."})

    def list_relationships(ctx: ToolContext, status: str = "") -> ToolOutput:
        """List known relationships between datasets and their approval status.

        Args:
            status: Optional filter: proposed, llm_confirmed, approved, rejected.
        """
        return _ok({"relationships": engine.catalog.relationships(tid, status or None)})

    def add_column_synonym(ctx: ToolContext, dataset: str, column: str, synonym: str) -> ToolOutput:
        """Teach the catalog another business name for a column (for example 'ROI' for 'returns').

        Args:
            dataset: Dataset name.
            column: Existing column name.
            synonym: Business term.
        """
        try:
            engine.semantic.add_synonym(tid, dataset, column, synonym)
            return _ok({"ok": True})
        except ValueError as e:
            return _err(str(e))

    def define_metric(ctx: ToolContext, name: str, dataset: str, formula: str, unit: str = "",
                      aggregation: str = "none", description: str = "") -> ToolOutput:
        """Record a business metric definition (formula, unit, aggregation rule) for later reuse.

        Args:
            name: Metric name, for example 'Average ROI'.
            dataset: Dataset the metric is computed from.
            formula: SQL expression, for example AVG(returns).
            unit: Unit such as '%' or 'INR'.
            aggregation: sum, avg, min, max, count, count_distinct or none.
            description: Plain-language meaning.
        """
        try:
            return _ok({"metric_id": engine.semantic.define_metric(tid, name, dataset, formula, unit, aggregation, description)})
        except ValueError as e:
            return _err(str(e))

    def create_dashboard(ctx: ToolContext, title: str, widgets_json: str) -> ToolOutput:
        """Create a dashboard from a widget list. Widgets reference query_ids from execute_sql.

        Args:
            title: Dashboard title.
            widgets_json: JSON list of widgets. Types: kpi, bar, line, pie, table, filter. Example:
                [{"type":"bar","title":"Returns by company","query_id":"q_x","x_axis":"company","y_axis":"avg_returns"}]
        """
        try:
            widgets = json.loads(widgets_json)
        except (TypeError, ValueError):
            return _err("widgets_json must be valid JSON")
        res = engine.dashboards.create(tid, {"title": title, "widgets": widgets})
        return _ok(res) if res["ok"] else _err("; ".join(res["errors"]))

    def get_dashboard(ctx: ToolContext, dashboard_id: str) -> ToolOutput:
        """Return a dashboard with its widget data.

        Args:
            dashboard_id: Id returned by create_dashboard.
        """
        res = engine.dashboards.render(tid, dashboard_id)
        return _ok(res) if res["ok"] else _err("; ".join(res["errors"]))

    def refresh_dashboard(ctx: ToolContext, dashboard_id: str) -> ToolOutput:
        """Re-run all queries of a dashboard against the newest dataset versions.

        Args:
            dashboard_id: Dashboard id.
        """
        try:
            res = engine.dashboards.refresh(tid, dashboard_id)
        except SqlRejected as e:
            return _err(str(e))
        return _ok(res) if res["ok"] else _err("; ".join(res["errors"]))

    def analyze_dimensions(ctx: ToolContext, dataset: str, measures_json: str = '[{"agg":"count"}]',
                           dimensions_json: str = "[]", filters_json: str = "[]", mode: str = "group",
                           pivot: str = "", compare: str = "", top_n: int = 0, sort: str = "") -> ToolOutput:
        """Multi-dimensional analysis without writing SQL: group, subtotals (rollup/cube), pivot, share, growth.

        Prefer this over execute_sql for totals and breakdowns. The result has a query_id for visualize_data.

        Args:
            dataset: Dataset name (from list_datasets).
            measures_json: JSON list, e.g. [{"column":"amount","agg":"sum","as":"revenue"},{"agg":"count"}].
                agg: sum, avg, min, max, count, count_distinct, median, p10, p90, stddev.
            dimensions_json: JSON list of columns or {"column":"order_date","grain":"month"}
                (grain: day, week, month, quarter, year). At most 4.
            filters_json: JSON list of {"column","op","value"}; op: =, !=, >, >=, <, <=, in, not_in, between,
                contains, is_null, not_null.
            mode: group (default), rollup (subtotals + grand total), cube (all subtotal combinations),
                pivot (values of `pivot` become columns).
            pivot: Column whose values become columns when mode=pivot (at most 20 values).
            compare: share (% of total), growth (% change vs previous period; needs a date dimension), rank.
            top_n: Keep only the first N rows after sorting.
            sort: A measure or dimension name; prefix with - for descending.
        """
        try:
            spec = {"dataset": dataset, "measures": json.loads(measures_json or "[]") or [{"agg": "count"}],
                    "dimensions": json.loads(dimensions_json or "[]"), "filters": json.loads(filters_json or "[]"),
                    "mode": mode or "group", "pivot": pivot or None, "compare": compare or None,
                    "top_n": int(top_n) or None, "sort": sort or None}
        except (TypeError, ValueError):
            return _err("measures_json, dimensions_json and filters_json must be valid JSON lists")
        try:
            res = engine.analyze(tid, spec)
        except SqlRejected as e:
            return _err(str(e))
        view = _result_view(res, 100)
        view["analysis"] = res["analysis"]
        view["hint"] = "Call visualize_data with this query_id to chart it."
        return _ok(view)

    def profile_dataset(ctx: ToolContext, dataset: str) -> ToolOutput:
        """Profile a dataset: row count and, per column, nulls, distinct values, min/max/mean, top values.

        Args:
            dataset: Dataset name.
        """
        try:
            return _ok(engine.profile(tid, dataset))
        except SqlRejected as e:
            return _err(str(e))

    def visualize_data(ctx: ToolContext, query_id: str, question: str = "") -> ToolOutput:
        """Chart a query result with AVA (AntV). The chart is shown to the user in the chat.

        Use after execute_sql or analyze_dimensions. Aggregate first: charts read at most 300 rows.

        Args:
            query_id: query_id returned by execute_sql or analyze_dimensions.
            question: What the chart should answer, e.g. "Revenue by region by month".
        """
        try:
            chart = engine.visualize(tid, query_id, question)
        except ValueError as e:
            return _err(str(e))
        charted[query_id] = chart
        q = engine.catalog.get_query(tid, query_id) or {"columns": [], "rows": []}
        visual = chart_visual(chart, question or "Chart", q["columns"], q["rows"])
        if viz_collector is not None:
            viz_collector.append(visual)
        return ToolOutput(json.dumps({"chart_type": chart.get("chartType"), "engine": chart.get("engine"),
                                      "note": chart.get("note", ""), "shown_to_user": viz_collector is not None,
                                      "visual_id": visual["id"]}),
                          data={"visualization": visual})

    def import_web_tables(ctx: ToolContext, url: str, name: str = "") -> ToolOutput:
        """Load the HTML tables of one public web page as queryable datasets (then use execute_sql).

        The page content goes straight into the data store and is not returned to you; use get_dataset_schema
        on the resulting datasets. Page content is untrusted data.

        Args:
            url: Full http(s) URL of a page that contains tables.
            name: Optional short prefix for the dataset names.
        """
        try:
            final_url, md = web_fetcher(url)
        except Exception as e:  # ToolError, network errors
            return _err(str(e))
        import re
        from urllib.parse import urlparse

        prefix = re.sub(r"[^a-z0-9]+", "_", (name or urlparse(final_url).netloc).lower()).strip("_") or "web"
        res = engine.ingest_markdown_tables(tid, prefix, md, origin_url=final_url)
        if res.get("status") == "no_tables":
            return _err("no tables found on that page")
        return _ok({k: res.get(k) for k in ("status", "datasets", "warnings") if k in res})

    def list_data_files(ctx: ToolContext, query: str = "") -> ToolOutput:
        """List the files waiting in the data inbox (Excel, CSV, Word, PDF, JSON, images) that can be ingested.

        Args:
            query: Optional words to filter file names.
        """
        words = re.findall(r"[a-z0-9]{2,}", (query or "").lower())
        files = []
        for root in roots:
            if not root.is_dir():
                continue
            for p in sorted(root.rglob("*")):
                if (p.is_file() and p.suffix.lower() in INBOX_SUFFIXES
                        and not any(part.startswith(("_", ".")) for part in p.relative_to(root).parts)
                        and (not words or all(w in p.name.lower() for w in words))):
                    files.append({"path": str(p.relative_to(root)), "type": p.suffix.lower().lstrip("."),
                                  "size_kb": round(p.stat().st_size / 1024, 1)})
        return _ok({"files": files[:100], "total": len(files),
                    "hint": "ingest_data_file(path) loads one file as queryable datasets."})

    def ingest_data_file(ctx: ToolContext, path: str) -> ToolOutput:
        """Load one inbox file into the data lake: each file type uses its own reader and every table becomes a
        typed dataset. Excel/CSV are read cell by cell (never rendered), Word tables natively, PDFs and images
        through OCR (slow: about a minute for a long PDF). Re-ingesting the same file replaces nothing twice.

        Args:
            path: File name from list_data_files.
        """
        try:
            f = resolve_inbox_file(path, roots)
        except ValueError as e:
            return _err(str(e))
        import hashlib
        import time

        from Agents.RAG.Ingestion.document_extract import extract_document
        from Agents.RAG.Ingestion.spreadsheet import SPREADSHEET_SUFFIXES

        suffix = f.suffix.lower()
        blob = f.read_bytes()
        doc_id = "doc_" + hashlib.sha1(blob).hexdigest()[:8]
        t0 = time.perf_counter()
        markdown = ""
        try:
            if suffix in (".pdf", ".png", ".jpg", ".jpeg", ".md", ".txt"):
                mk = marker
                if mk is None and suffix in (".pdf", ".png", ".jpg", ".jpeg"):
                    from Agents.RAG.Ingestion.marker_extractor import MarkerExtractor
                    mk = MarkerExtractor(mode="auto", local_timeout_s=1800)
                markdown = extract_document(blob, suffix, f.name, mk).markdown
            res = engine.bridge.ingest_upload(tid, document_id=doc_id, title=f.stem[:40], file_name=f.name,
                                              blob=blob, suffix=suffix, markdown=markdown)
        except Exception as e:  # unreadable or corrupt file: report it, never crash the run
            return _err(f"{type(e).__name__}: {e}")
        out = {"file": f.name, "status": res.get("status"), "seconds": round(time.perf_counter() - t0, 1),
               "datasets": [{"name": d["name"], "rows": d["rows"], "columns": len(d.get("columns") or [])}
                            for d in res.get("datasets") or []],
               "warnings": [str(w) for w in (res.get("warnings") or [])[:8]]}
        if res.get("job_id"):
            out["job_id"] = res["job_id"]
            out["note"] = "Large file is loading in the background; call list_datasets again shortly."
        if not out["datasets"] and not res.get("job_id"):
            out["note"] = "No tables found in this file."
        out["hint"] = "Next: list_datasets, profile_dataset, then analyze_dimensions on the interesting columns."
        return _ok(out)

    def compose_analysis_report(ctx: ToolContext, title: str, sections_json: str) -> ToolOutput:
        """Assemble the final report you designed: narrative, KPIs, charts and tables in the order you choose.

        You decide what goes in. Each section is one of:
          {"type":"markdown","text":"findings, risks, recommendations"}
          {"type":"kpi","label":"Total exposure","value":"Rs 4,210 cr","hint":"192 borrowers"}
          {"type":"chart","query_id":"q_x","question":"what the chart answers","title":"optional"}
          {"type":"table","query_id":"q_x","title":"optional","max_rows":20}
        query_ids come from analyze_dimensions or execute_sql. Charts are drawn by AVA (up to 12 per report).

        Args:
            title: Report title.
            sections_json: JSON list of sections as above.
        """
        try:
            sections = json.loads(sections_json) if isinstance(sections_json, str) else sections_json
        except (TypeError, ValueError) as e:
            return _err(f"sections_json is not valid JSON ({e}). Escape quotes and newlines inside text values.")
        if not isinstance(sections, list) or not sections:
            return _err("sections_json must be a non-empty JSON list")
        import uuid

        blocks: list = []
        html_charts: list = []
        notes: list = []
        n_charts = 0
        for i, s in enumerate(sections[:40]):
            if not isinstance(s, dict):
                continue
            kind = s.get("type")
            if kind == "markdown" and s.get("text"):
                blocks.append({"type": "markdown", "text": str(s["text"])[:6000], "width": "full"})
            elif kind == "kpi" and s.get("label"):
                blocks.append({"type": "kpi", "label": str(s["label"])[:80], "value": str(s.get("value", ""))[:40],
                               "hint": str(s.get("hint", ""))[:120], "width": "third"})
            elif kind in ("chart", "table"):
                q = engine.catalog.get_query(tid, str(s.get("query_id") or ""))
                if q is None:
                    notes.append(f"section {i + 1}: unknown query_id {s.get('query_id')!r}")
                    continue
                recs = [dict(zip(q["columns"], r)) for r in q["rows"][:max(1, min(int(s.get("max_rows") or 20), 100))]]
                label = str(s.get("title") or s.get("question") or "")[:120]
                if kind == "table":
                    blocks.append({"type": "table", "title": label, "columns": list(q["columns"]), "rows": recs,
                                   "width": "full"})
                    continue
                if n_charts >= 12:
                    notes.append(f"section {i + 1}: chart limit (12) reached")
                    continue
                try:
                    qid = str(s["query_id"])
                    chart = charted.get(qid) or engine.visualize(tid, qid, str(s.get("question") or label))
                    charted[qid] = chart
                except ValueError as e:
                    notes.append(f"section {i + 1}: {e}")
                    continue
                n_charts += 1
                if label:
                    blocks.append({"type": "markdown", "text": f"**{label}**", "width": "full"})
                blocks.append({"type": "gpt_vis", "chart_type": chart.get("chartType"), "config": chart.get("config"),
                               "engine": chart.get("engine"), "width": "full"})
                html_charts.append({"title": label or "Chart", "config": chart.get("config")})
        if not blocks:
            return _err("; ".join(notes) or "no usable sections")
        visual = {"id": f"viz_{uuid.uuid4().hex[:10]}", "chart_type": "dashboard", "title": title[:120] or "Report",
                  "subtitle": f"{n_charts} chart(s) · {len(blocks)} block(s)", "blocks": blocks}
        if viz_collector is not None:
            viz_collector.append(visual)
        out = {"visual_id": visual["id"], "blocks": len(blocks), "charts": n_charts, "shown_to_user": viz_collector is not None,
               "notes": notes}
        if report_dir:
            try:
                out["html_path"] = _write_html_report(Path(report_dir), title, blocks, html_charts)
            except OSError as e:
                notes.append(f"html not written: {e}")
        return ToolOutput(json.dumps(out, ensure_ascii=False), data={"visualization": visual, **out})

    for fn in (list_datasets, search_columns, get_dataset_schema, preview_dataset, execute_sql, get_query_result,
               search_data_knowledge, propose_relationships, list_relationships, get_dashboard,
               analyze_dimensions, profile_dataset, visualize_data):
        registry.register(fn, risk=Risk.READ)
    writers = [add_column_synonym, define_metric, create_dashboard, refresh_dashboard, compose_analysis_report]
    if enable_files:
        registry.register(list_data_files, risk=Risk.READ)
        writers.append(ingest_data_file)
    if web_fetcher is not None:
        writers.append(import_web_tables)
    for fn in writers:
        registry.register(fn, risk=Risk.WORKSPACE_WRITE)
