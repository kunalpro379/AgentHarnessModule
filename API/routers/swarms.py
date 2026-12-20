from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from API import schemas
from API.deps import _get_or_build_agent, _load_active_config_dict, _resolve_user_id


def swarm_router() -> APIRouter:
    r = APIRouter(prefix="/v1/swarms", tags=["swarms"])

    @r.get("/architectures")
    async def get_architectures():
        from Agents.MultiAgents.Architectures import list_architectures
        return {"architectures": list_architectures()}

    @r.get("/runs")
    async def list_all_runs():
        from Agents.MultiAgents.Architectures import list_inprocess_runs
        from Agents.MultiAgents.SwarmHarness.home import RUNS

        inproc = list_inprocess_runs(50)
        external = []
        if RUNS.exists():
            for p in sorted(RUNS.glob("*/")):
                external.append({"id": p.name, "mode": "external", "state": "external"})
        return {"runs": inproc, "external": external}

    @r.post("/run")
    async def run_dynamic_swarm(body: dict[str, Any], request: Request):
        from Agents.MultiAgents.Architectures import run_architecture
        from Agents.SelfImproving.factory import list_custom_agents

        task = str(body.get("task") or "").strip()
        if not task:
            raise HTTPException(status_code=400, detail="task is required.")
        architecture = str(body.get("architecture") or "adaptive")
        name = str(body.get("name") or "dynamic-swarm")
        entry_point = str(body.get("entry_point") or "")
        rounds = int(body.get("rounds") or 1)
        agents = body.get("agents")
        uid = _resolve_user_id(request)
        if not isinstance(agents, list) or not agents:
            saved = list_custom_agents(user_id=uid)
            if saved:
                agents = [{"name": a["name"], "role": a["role"]} for a in saved[:5]]
            else:
                cfg = _load_active_config_dict()
                subs = cfg.get("subagents") or []
                agents = [
                    {"name": s.get("id") or s.get("name"), "role": s.get("role") or s.get("prompt") or "Specialist"}
                    for s in subs if isinstance(s, dict)
                ]
        active_name = _load_active_config_dict().get("name") or "support-copilot"
        inst = await asyncio.to_thread(_get_or_build_agent, active_name, uid)
        if inst.harness is None:
            raise HTTPException(status_code=500, detail="Active agent harness is not available.")
        res = await asyncio.to_thread(
            run_architecture,
            inst.harness,
            architecture,
            task,
            agents,
            entry_point=entry_point,
            name=name,
            rounds=rounds,
            user_id=uid,
        )
        return res

    # ---- Self-Creating & Self-Improving Agents ----

    @r.get("/custom-agents")
    async def get_custom_agents(request: Request):
        from Agents.SelfImproving.factory import list_custom_agents
        uid = _resolve_user_id(request)
        return {"agents": list_custom_agents(user_id=uid)}

    @r.post("/custom-agents")
    async def create_agent_endpoint(body: dict[str, Any], request: Request):
        from Agents.SelfImproving.factory import create_custom_agent
        uid = _resolve_user_id(request)
        try:
            rec = create_custom_agent(
                name=str(body.get("name") or ""),
                role=str(body.get("role") or ""),
                system_prompt=str(body.get("system_prompt") or ""),
                architecture=str(body.get("architecture") or "swarm"),
                tools=list(body.get("tools") or []),
                workflows=list(body.get("workflows") or []),
                mcp_servers=list(body.get("mcp_servers") or []),
                patterns=list(body.get("patterns") or ["react", "reflection"]),
                model=body.get("model") or None,
                temperature=float(body.get("temperature", 0.2)),
                scope=str(body.get("scope") or "global"),
                owner_user_id=uid,
                created_by="user",
            )
            return {"agent": rec}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @r.post("/custom-agents/{agent_id}/improve")
    async def improve_agent_endpoint(agent_id: str, body: dict[str, Any]):
        from Agents.SelfImproving.factory import improve_custom_agent
        try:
            rec = improve_custom_agent(
                agent_id,
                lesson=str(body.get("lesson") or ""),
                prompt_patch=body.get("system_prompt") or None,
                architecture=body.get("architecture") or None,
                tools=body.get("tools"),
                workflows=body.get("workflows"),
                patterns=body.get("patterns"),
                temperature=body.get("temperature"),
                improved_by="user",
            )
            return {"agent": rec}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @r.post("/custom-agents/{agent_id}/feedback")
    async def feedback_agent_endpoint(agent_id: str, body: dict[str, Any], request: Request):
        from Agents.SelfImproving.factory import record_agent_feedback
        uid = _resolve_user_id(request)
        try:
            rec = record_agent_feedback(
                agent_id,
                rating=int(body.get("rating", 5)),
                note=str(body.get("note") or ""),
                task=str(body.get("task") or ""),
                user_id=uid,
            )
            return {"agent": rec}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @r.delete("/custom-agents/{agent_id}")
    async def delete_agent_endpoint(agent_id: str):
        from Agents.SelfImproving.factory import delete_custom_agent
        if not delete_custom_agent(agent_id):
            raise HTTPException(status_code=404, detail="Custom agent not found.")
        return {"deleted": agent_id}

    # ---- External SwarmHarness YAML endpoints ----

    @r.post("/launch", response_model=schemas.SwarmRunResponse)
    async def launch_swarm(body: schemas.SwarmLaunchRequest):
        """Validate + launch a swarm YAML through the swarm harness."""
        from Agents.MultiAgents.SwarmHarness.config import Caps, load
        from Agents.MultiAgents.SwarmHarness.launch import launch as swarm_launch
        from Agents.MultiAgents.SwarmHarness.validate import validate

        if body.yaml_path:
            from pathlib import Path
            path = Path(body.yaml_path)
            text, label = path.read_text(encoding="utf-8"), str(path)
        elif body.yaml_text:
            text, label = body.yaml_text, "<inline>"
        else:
            raise HTTPException(status_code=400, detail="provide yaml_path or yaml_text")

        caps = Caps(max_agents=body.max_agents, max_total_tokens=body.max_total_tokens)
        config = load(label, text)
        problems = validate(config, caps, base=None)
        if problems:
            raise HTTPException(status_code=422, detail="\n".join(problems))
        run_id = swarm_launch(label, caps=caps, text=text, project=body.project)
        return schemas.SwarmRunResponse(run_id=run_id)

    @r.get("")
    async def list_swarms():
        from Agents.MultiAgents.SwarmHarness.home import RUNS
        if not RUNS.exists():
            return []
        return sorted(p.name for p in RUNS.glob("*/"))

    @r.get("/{run_id}", response_model=schemas.SwarmSummaryResponse)
    async def swarm_summary(run_id: str):
        from Agents.MultiAgents.Architectures import get_inprocess_run
        from Agents.MultiAgents.SwarmHarness.views import summary

        inproc = get_inprocess_run(run_id)
        if inproc is not None:
            return schemas.SwarmSummaryResponse(
                id=inproc["id"],
                state=inproc["state"],
                outcome=inproc.get("final_output") or inproc.get("error"),
                agents=inproc.get("agents"),
                url=None,
            )
        info = summary(run_id)
        return schemas.SwarmSummaryResponse(**{k: info.get(k) for k in ("id", "state", "outcome", "agents", "url")})

    @r.post("/{run_id}/stop")
    async def stop_swarm(run_id: str):
        from Agents.MultiAgents.SwarmHarness.supervisor import stop as swarm_stop
        swarm_stop(run_id)
        return {"stopped": run_id}

    return r
