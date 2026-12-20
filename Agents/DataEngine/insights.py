"""Agent-designed insights for one workspace: the agent studies the uploaded datasets and composes a dashboard.

The Knowledge Base pages show the result under the upload area. A run starts when the set of datasets has
changed (the page asks for it) and executes in a background thread, one at a time, so the server stays light.
The LLM chooses the dimensions, measures and charts; nothing here is hardcoded per file type or column.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

SYSTEM = (
    "You are a senior data analyst. The user's uploaded files are already loaded as datasets. Tools: list_datasets, "
    "get_dataset_schema, profile_dataset, preview_dataset, analyze_dimensions (group/rollup/cube/pivot/share/growth/"
    "rank), execute_sql, compose_analysis_report. Work in this order: list the datasets, profile the ones that "
    "matter (skip tiny or purely textual ones), run 4 to 8 analyses along DIFFERENT dimensions (composition, ranking, "
    "trend over time, concentration, distribution, comparison between segments), then call compose_analysis_report "
    "exactly once with valid JSON: a short markdown summary, 3 to 6 KPIs, at most 8 charts "
    "({type:chart, query_id, question, title}) and 1 or 2 tables. Do NOT call visualize_data; charts go inside the "
    "report. Quote only numbers from tool results, state units and currency only when the data shows them, never "
    "add figures from different sources as if they were one, and keep text values free of raw quotes/newlines "
    "that would break the JSON. After the report, reply with one sentence."
)
TASK = "Analyse every dataset in this workspace along several dimensions and compose the dashboard."


class InsightsService:
    def __init__(self, engine: Any, model_factory: Callable[[], Any], max_steps: int = 24) -> None:
        self.engine = engine
        self.model_factory = model_factory
        self.max_steps = max_steps
        self._dir = Path(engine.root) / "insights"
        self._lock = threading.Lock()
        self._running: Dict[str, Dict[str, Any]] = {}
        self._gate = threading.Semaphore(1)       # one agent run at a time: bounded CPU and LLM load

    # -------------------------------------------------------------- state
    def _file(self, tenant: str) -> Path:
        return self._dir / f"{hashlib.sha1(tenant.encode()).hexdigest()[:16]}.json"

    def fingerprint(self, tenant: str) -> str:
        parts = sorted(f"{d['name']}:{d.get('rows')}" for d in self.engine.list_datasets(tenant))
        return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16] if parts else ""

    def _saved(self, tenant: str) -> Dict[str, Any]:
        try:
            return json.loads(self._file(tenant).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def state(self, tenant: str) -> Dict[str, Any]:
        fp = self.fingerprint(tenant)
        with self._lock:
            live = dict(self._running.get(tenant) or {})
        saved = self._saved(tenant)
        out: Dict[str, Any] = {"fingerprint": fp, "has_datasets": bool(fp)}
        if live:
            out.update(status=live["status"], steps=live["steps"][-12:], started_at=live["started_at"])
        else:
            out["status"] = saved.get("status", "idle") if fp else "idle"
        out["visual"] = saved.get("visual")
        out["error"] = saved.get("error") if not live else None
        out["updated_at"] = saved.get("updated_at")
        out["stale"] = bool(fp) and saved.get("fingerprint") != fp
        # a failed run for this exact data set is not retried automatically (the person can press Refresh)
        out["failed_for_current"] = saved.get("status") == "error" and saved.get("fingerprint") == fp
        return out

    # -------------------------------------------------------------- run
    def start(self, tenant: str) -> Dict[str, Any]:
        fp = self.fingerprint(tenant)
        if not fp:
            return {**self.state(tenant), "started": False}
        with self._lock:
            if tenant in self._running:
                return {**self.state(tenant), "started": False}
            self._running[tenant] = {"status": "queued", "steps": [], "started_at": time.time()}
        threading.Thread(target=self._run, args=(tenant, fp), daemon=True, name="insights").start()
        return {**self.state(tenant), "started": True}

    def _step(self, tenant: str, text: str, status: str | None = None) -> None:
        with self._lock:
            live = self._running.get(tenant)
            if live is not None:
                live["steps"].append(text)
                if status:
                    live["status"] = status

    def _run(self, tenant: str, fp: str) -> None:
        result: Dict[str, Any] = {"fingerprint": fp, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        with self._gate:
            self._step(tenant, "Studying your data", "running")
            try:
                result.update(self._agent(tenant))
            except Exception as exc:               # LLM down, bad key, tool crash: surface it, never kill the server
                result.update(status="error", error=f"{type(exc).__name__}: {exc}"[:400])
        if result.get("status") == "error":           # keep the last good dashboard visible
            result["visual"] = self._saved(tenant).get("visual")
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._file(tenant).write_text(json.dumps(result, default=str), encoding="utf-8")
        finally:
            with self._lock:
                self._running.pop(tenant, None)

    def _agent(self, tenant: str) -> Dict[str, Any]:
        from Agents.Agents.EventLoops.loop import EventLoop
        from Agents.Tools.BaseTool import ToolContext
        from Agents.Tools.DataTools import register_data_tools
        from Agents.Tools.Registry import ToolRegistry

        reg, shown = ToolRegistry(), []
        register_data_tools(reg, self.engine, tenant, viz_collector=shown, enable_files=False)
        labels = {"list_datasets": "Listing datasets", "profile_dataset": "Profiling a dataset",
                  "get_dataset_schema": "Reading a schema", "preview_dataset": "Previewing rows",
                  "analyze_dimensions": "Running a multi-dimensional analysis", "execute_sql": "Running a query",
                  "compose_analysis_report": "Composing the dashboard"}

        def on_event(e: Any) -> None:
            data = getattr(e, "data", None) or {}
            if type(e).__name__ == "ToolCallEvent" and data.get("name"):
                self._step(tenant, labels.get(data["name"], str(data["name"])))

        loop = EventLoop(self.model_factory(), tools=reg, tool_context=ToolContext(workspace=Path(self.engine.root)),
                         max_steps=self.max_steps, system_prompt=SYSTEM, on_event=on_event)
        res = loop.run(TASK)
        visuals: List[dict] = [v for v in shown if v.get("chart_type") == "dashboard"]
        if not visuals:
            return {"status": "error", "error": (res.error or "The agent did not produce a dashboard.")[:300]}
        return {"status": "done", "visual": visuals[-1], "summary": (res.output or "")[:600]}


def insights_for(engine: Any, model_factory: Callable[[], Any]) -> InsightsService:
    svc = getattr(engine, "_insights", None)
    if svc is None:
        svc = engine._insights = InsightsService(engine, model_factory)
    return svc
