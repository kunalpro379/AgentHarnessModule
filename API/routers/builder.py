from __future__ import annotations

from typing import TYPE_CHECKING, Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

if TYPE_CHECKING:
    from Agents.facade import AgentVerse

from API import schemas
from API.deps import _BUILT_AGENTS, _load_active_config_dict, _save_active_config_dict


def builder_router() -> APIRouter:
    r = APIRouter(prefix="/v1/builder", tags=["builder"])

    @r.get("/config")
    async def get_config():
        return {"config": _load_active_config_dict()}

    @r.put("/config", response_model=schemas.BuildAgentResponse)
    async def save_config(body: schemas.BuildAgentRequest):
        import asyncio
        from Agents.Builder import AgentVerseBuilder

        saved = _save_active_config_dict(body.config)
        builder = AgentVerseBuilder(saved)
        if not body.run_harness:
            builder.without_harness()
        instance = await asyncio.to_thread(builder.build)
        key = instance.config.name or "agent"
        _BUILT_AGENTS[key] = instance
        return schemas.BuildAgentResponse(
            name=instance.config.name,
            workspace=str(instance.workspace),
            roster=instance.roster,
            patterns=instance.pattern_names,
            swarm_run_id=(instance.swarm or {}).get("run_id"),
            harness_started=instance.harness is not None,
        )

    @r.post("/agents", response_model=schemas.BuildAgentResponse)
    async def build_agent(body: schemas.BuildAgentRequest):
        """Build a fully-configured agent (model/tools/memory/workers/
        subagents/swarm/patterns/HITL/workflows) via AgentVerseBuilder."""
        from Agents.Builder import AgentVerseBuilder

        builder = AgentVerseBuilder(body.config)
        if not body.run_harness:
            builder.without_harness()
        instance = builder.build()
        key = instance.config.name or "agent"
        _BUILT_AGENTS[key] = instance
        return schemas.BuildAgentResponse(
            name=instance.config.name,
            workspace=str(instance.workspace),
            roster=instance.roster,
            patterns=instance.pattern_names,
            swarm_run_id=(instance.swarm or {}).get("run_id"),
            harness_started=instance.harness is not None,
        )

    @r.get("/agents")
    async def list_built_agents():
        return {name: {"workspace": str(i.workspace),
                       "patterns": i.pattern_names,
                       "subagents": list(i.roster),
                       "swarm_run_id": (i.swarm or {}).get("run_id"),
                       "swarm_mode": (i.swarm or {}).get("mode"),
                       "swarm_agents": [a.get("name") for a in (i.swarm or {}).get("agents") or []]}
                for name, i in _BUILT_AGENTS.items()}

    @r.get("/patterns", response_model=schemas.PatternCatalogResponse)
    async def pattern_catalog():
        from Agents.Builder.patterns import list_patterns
        return schemas.PatternCatalogResponse(groups=list_patterns())

    return r


