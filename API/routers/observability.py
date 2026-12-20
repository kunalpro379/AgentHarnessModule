from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter


def _read_json_list(p: Path) -> list[dict[str, Any]]:
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def observability_router() -> APIRouter:
    r = APIRouter(prefix="/v1/observability", tags=["observability"])

    @r.get("/jobs")
    async def list_jobs():
        """Unified real feed of Swarm runs, Workflow runs, and RAG pipeline runs."""
        from Agents.MultiAgents.Architectures import list_inprocess_runs

        jobs: list[dict[str, Any]] = []
        for s in list_inprocess_runs(40):
            jobs.append({
                "id": s.get("id"),
                "kind": "swarm",
                "title": f"{s.get('name', 'swarm')} ({s.get('architecture', 'swarm')})",
                "state": s.get("state", "completed"),
                "detail": s.get("task", ""),
                "agents": s.get("agents") or [],
                "started_at": s.get("started_at"),
                "finished_at": s.get("finished_at"),
                "output": (s.get("final_output") or s.get("error") or "")[:1500],
            })
        for w in _read_json_list(Path(".agents") / "workflow_runs.json")[-40:]:
            jobs.append({
                "id": w.get("run_id"),
                "kind": "workflow",
                "title": f"Workflow: {w.get('workflow_name') or w.get('workflow_id')}",
                "state": w.get("state", "completed"),
                "detail": w.get("input", ""),
                "agents": [],
                "started_at": w.get("started_at"),
                "finished_at": w.get("finished_at"),
                "output": (w.get("output") or w.get("error") or "")[:1500],
            })
        for rp in _read_json_list(Path(".agents") / "rag_pipelines.json")[-40:]:
            jobs.append({
                "id": rp.get("id"),
                "kind": "rag",
                "title": f"RAG Ingest: {rp.get('title')}",
                "state": rp.get("state", "completed"),
                "detail": f"{rp.get('chunks', 1)} chunks · {rp.get('bytes', 0)} bytes",
                "agents": [],
                "started_at": rp.get("created_at"),
                "finished_at": rp.get("created_at"),
                "output": rp.get("path", ""),
            })
        jobs.sort(key=lambda j: float(j.get("started_at") or 0), reverse=True)
        return {"jobs": jobs}

    @r.get("/traces")
    async def list_traces():
        from Agents.MultiAgents.Architectures import list_inprocess_runs
        return {"traces": list_inprocess_runs(20)}

    @r.get("/events")
    async def stream_events():
        from Agents.MultiAgents.Architectures import list_inprocess_runs
        events = []
        for s in list_inprocess_runs(15):
            for ev in s.get("events") or []:
                events.append({**ev, "run_id": s.get("id"), "architecture": s.get("architecture")})
        events.sort(key=lambda e: float(e.get("at") or 0), reverse=True)
        return {"events": events[:100]}

    return r
