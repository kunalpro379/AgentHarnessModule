"""Dashboards as JSON specs. The agent chooses WHAT to show (query_id, chart type, axes);
the frontend renders fixed widgets. Raw rows never pass through the model.

Spec:
  {"title": "...", "widgets": [{"type": "kpi|bar|line|pie|table|filter", "title": "...", "query_id": "q_...",
                                "x_axis": "col", "y_axis": "col", "value_column": "col", "column": "col"}]}
"""
from __future__ import annotations

from typing import Any, Dict, List

from Agents.DataEngine.Analytics.engine import AnalyticsEngine
from Agents.DataEngine.Catalog.store import CatalogStore

WIDGET_TYPES = ("kpi", "bar", "line", "pie", "table", "filter")
MAX_WIDGETS = 24
RENDER_ROW_CAP = 500


class DashboardService:
    def __init__(self, catalog: CatalogStore, analytics: AnalyticsEngine) -> None:
        self.catalog = catalog
        self.analytics = analytics

    def validate(self, tenant_id: str, spec: Dict[str, Any]) -> List[str]:
        errors: List[str] = []
        if not isinstance(spec, dict) or not str(spec.get("title") or "").strip():
            return ["spec needs a non-empty 'title'"]
        widgets = spec.get("widgets")
        if not isinstance(widgets, list) or not widgets:
            return ["spec needs a non-empty 'widgets' list"]
        if len(widgets) > MAX_WIDGETS:
            errors.append(f"at most {MAX_WIDGETS} widgets are allowed")
        for i, w in enumerate(widgets[:MAX_WIDGETS]):
            tag = f"widget {i + 1}"
            if not isinstance(w, dict) or w.get("type") not in WIDGET_TYPES:
                errors.append(f"{tag}: type must be one of {', '.join(WIDGET_TYPES)}")
                continue
            q = self.catalog.get_query(tenant_id, str(w.get("query_id") or ""))
            if q is None:
                errors.append(f"{tag}: query_id {w.get('query_id')!r} does not exist for this tenant; run execute_sql first")
                continue
            cols = set(q["columns"])
            needed = {"bar": ("x_axis", "y_axis"), "line": ("x_axis", "y_axis"), "pie": ("x_axis", "y_axis"),
                      "filter": ("column",), "kpi": (), "table": ()}[w["type"]]
            for key in needed:
                if w.get(key) not in cols:
                    errors.append(f"{tag}: {key} must be one of the query columns {sorted(cols)}")
            if w["type"] == "kpi" and w.get("value_column") not in (None, *cols):
                errors.append(f"{tag}: value_column must be one of {sorted(cols)}")
        return errors

    def create(self, tenant_id: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        errors = self.validate(tenant_id, spec)
        if errors:
            return {"ok": False, "errors": errors}
        clean = {"title": str(spec["title"]).strip(), "widgets": [dict(w) for w in spec["widgets"]]}
        return {"ok": True, "dashboard_id": self.catalog.save_dashboard(tenant_id, clean["title"], clean)}

    def list(self, tenant_id: str) -> List[Dict[str, Any]]:
        return self.catalog.list_dashboards(tenant_id)

    def render(self, tenant_id: str, dashboard_id: str) -> Dict[str, Any]:
        d = self.catalog.get_dashboard(tenant_id, dashboard_id)
        if d is None:
            return {"ok": False, "errors": ["unknown dashboard"]}
        out = []
        for w in d["spec"]["widgets"]:
            q = self.catalog.get_query(tenant_id, w["query_id"])
            data = {"columns": q["columns"], "rows": q["rows"][:RENDER_ROW_CAP], "truncated": q["truncated"]} if q else None
            if data and w["type"] == "kpi" and q["rows"]:
                col = w.get("value_column") or q["columns"][0]
                data["value"] = q["rows"][0][q["columns"].index(col)]
            out.append({**w, "data": data})
        return {"ok": True, "dashboard_id": dashboard_id, "title": d["title"], "widgets": out}

    def refresh(self, tenant_id: str, dashboard_id: str) -> Dict[str, Any]:
        """Re-run every widget query against the latest dataset versions and swap in the new query_ids."""
        d = self.catalog.get_dashboard(tenant_id, dashboard_id)
        if d is None:
            return {"ok": False, "errors": ["unknown dashboard"]}
        cache: Dict[str, str] = {}
        for w in d["spec"]["widgets"]:
            old = w["query_id"]
            if old not in cache:
                q = self.catalog.get_query(tenant_id, old)
                cache[old] = self.analytics.execute(tenant_id, q["sql"])["query_id"] if q else old
            w["query_id"] = cache[old]
        self.catalog.save_dashboard(tenant_id, d["title"], d["spec"], dashboard_id)
        return {"ok": True, "dashboard_id": dashboard_id, "queries_refreshed": len(cache)}
