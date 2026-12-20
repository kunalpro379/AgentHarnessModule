from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from API import schemas
from API.deps import _get_or_build_agent, _load_active_config_dict, _resolve_user_id

_LOCK = threading.Lock()
_CUSTOM_WF_FILE = Path(".agents") / "custom_workflows.json"
_RUNS_FILE = Path(".agents") / "workflow_runs.json"


def _load_json_list(p: Path) -> list[dict[str, Any]]:
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_json_list(p: Path, items: list[dict[str, Any]]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(items, indent=2, default=str), encoding="utf-8")


def _all_workflows() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        from Workflows.Registry.loader import load_flows
        from Workflows.Registry.workflow_registry import WorkflowRegistry

        reg = WorkflowRegistry()
        load_flows(reg)
        cfg = _load_active_config_dict()
        connected_ids = set((cfg.get("workflows") or {}).get("ids") or [])
        for wf in reg.list():
            from Workflows.Core.adapters import get_flow_adapter
            ad = get_flow_adapter(wf.workflow_id)
            items.append({
                "id": wf.workflow_id,
                "name": wf.name,
                "description": wf.description,
                "triggers": list(wf.triggers or []),
                "tags": list(wf.tags or []),
                "execution_mode": wf.execution_mode,
                "source": "builtin",
                "enabled": (not connected_ids) or (wf.workflow_id in connected_ids),
                "has_adapter": ad is not None,
                "adapter_tools": ad.tool_names() if ad is not None else {},
            })
    except Exception:
        pass
    with _LOCK:
        for cw in _load_json_list(_CUSTOM_WF_FILE):
            items.append({**cw, "source": "custom"})
    return items


def workflows_router() -> APIRouter:
    r = APIRouter(prefix="/v1/workflows", tags=["workflows"])

    @r.get("")
    async def list_workflows():
        return {"workflows": _all_workflows()}

    @r.post("")
    async def create_workflow(body: dict[str, Any]):
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Workflow name is required.")
        wf_id = str(body.get("id") or name.lower().replace(" ", "-")).strip()
        slug = "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in wf_id).strip("-")
        rec = {
            "id": slug,
            "name": name,
            "description": str(body.get("description") or f"Custom pluggable workflow: {name}"),
            "triggers": list(body.get("triggers") or []),
            "tags": list(body.get("tags") or ["custom"]),
            "execution_mode": str(body.get("execution_mode") or "agent"),
            "steps": list(body.get("steps") or []),
            "prompt_template": str(body.get("prompt_template") or ""),
            "enabled": bool(body.get("enabled", True)),
            "created_at": time.time(),
        }
        with _LOCK:
            items = [x for x in _load_json_list(_CUSTOM_WF_FILE) if x.get("id") != slug]
            items.append(rec)
            _save_json_list(_CUSTOM_WF_FILE, items)
        return {"workflow": {**rec, "source": "custom"}}

    @r.delete("/{wf_id}")
    async def delete_workflow(wf_id: str):
        with _LOCK:
            items = _load_json_list(_CUSTOM_WF_FILE)
            kept = [x for x in items if x.get("id") != wf_id]
            if len(kept) == len(items):
                raise HTTPException(status_code=404, detail="Custom workflow not found.")
            _save_json_list(_CUSTOM_WF_FILE, kept)
        return {"deleted": wf_id}

    @r.get("/runs")
    async def list_workflow_runs():
        with _LOCK:
            runs = _load_json_list(_RUNS_FILE)
        return {"runs": list(reversed(runs[-50:]))}

    @r.post("/{wf_id}/run")
    async def run_workflow(wf_id: str, body: dict[str, Any], request: Request):
        wfs = _all_workflows()
        wf = next((w for w in wfs if w["id"] == wf_id), None)
        if wf is None:
            raise HTTPException(status_code=404, detail=f"Workflow not found: {wf_id}")
        uid = _resolve_user_id(request)
        active_name = _load_active_config_dict().get("name") or "support-copilot"
        inst = await asyncio.to_thread(_get_or_build_agent, active_name, uid)
        if inst.harness is None:
            raise HTTPException(status_code=500, detail="Agent harness unavailable.")

        raw_input = body.get("input") or body.get("payload") or ""
        if isinstance(raw_input, dict):
            user_input = json.dumps(raw_input)
        else:
            user_input = str(raw_input)

        prompt = (
            f"Execute workflow '{wf['name']}' ({wf_id}).\n"
            f"Description: {wf.get('description', '')}\n"
            + (f"Steps: {json.dumps(wf['steps'])}\n" if wf.get("steps") else "")
            + (f"Template: {wf['prompt_template']}\n" if wf.get("prompt_template") else "")
            + f"\nInput:\n{user_input or 'Run default workflow check.'}"
        )
        run_id = f"wf-{uuid.uuid4().hex[:10]}"
        rec: dict[str, Any] = {
            "run_id": run_id,
            "workflow_id": wf_id,
            "workflow_name": wf["name"],
            "state": "running",
            "input": user_input,
            "output": "",
            "error": None,
            "started_at": time.time(),
            "finished_at": None,
            "user_id": uid,
        }
        with _LOCK:
            runs = _load_json_list(_RUNS_FILE)
            runs.append(rec)
            _save_json_list(_RUNS_FILE, runs[-100:])
        try:
            from Workflows.Core.adapters import get_flow_adapter
            adapter = get_flow_adapter(wf_id)
            if adapter is not None:
                from API.deps import _user_store_dir
                out = await asyncio.to_thread(
                    adapter.invoke,
                    raw_input,
                    {"user_id": uid, "memory_path": str(_user_store_dir(uid) / "memory")},
                )
                rec["output"] = out if isinstance(out, str) else json.dumps(out, indent=2, default=str)
                rec["mode"] = "adapter"
            else:
                res = await asyncio.to_thread(inst.harness.run, prompt)
                rec["output"] = res if isinstance(res, str) else getattr(res, "text", None) or str(res)
                rec["mode"] = "agent"
            rec["state"] = "completed"
        except Exception as exc:
            rec["error"] = str(exc)
            rec["state"] = "failed"
        rec["finished_at"] = time.time()
        with _LOCK:
            runs = _load_json_list(_RUNS_FILE)
            for i, r_item in enumerate(runs):
                if r_item.get("run_id") == run_id:
                    runs[i] = rec
                    break
            _save_json_list(_RUNS_FILE, runs[-100:])
        return rec

    @r.get("/{wf_id}/runs/{run_id}/state")
    async def get_state(wf_id: str, run_id: str):
        with _LOCK:
            runs = _load_json_list(_RUNS_FILE)
        rec = next((x for x in runs if x.get("run_id") == run_id and x.get("workflow_id") == wf_id), None)
        if rec is None:
            raise HTTPException(status_code=404, detail="Workflow run not found.")
        return rec

    @r.post("/{wf_id}/runs/{run_id}/resume")
    async def resume(wf_id: str, run_id: str, body: schemas.ResumeRequest):
        return {"resumed": True, "workflow_id": wf_id, "run_id": run_id}

    return r
