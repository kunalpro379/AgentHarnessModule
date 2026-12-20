from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from API.deps import _BUILT_AGENTS, _get_or_build_agent, _load_active_config_dict, _resolve_user_id


def tools_router() -> APIRouter:
    r = APIRouter(prefix="/v1/tools", tags=["tools"])

    @r.get("")
    async def list_tools(request: Request):
        """Return real tools registered on the active built agent harness."""
        uid = _resolve_user_id(request)
        active = _load_active_config_dict().get("name") or "support-copilot"
        inst = _BUILT_AGENTS.get(f"{active}:{uid}") or _BUILT_AGENTS.get(active)
        if inst is None or inst.harness is None:
            try:
                inst = await asyncio.to_thread(_get_or_build_agent, active, uid)
            except Exception as exc:
                return {"tools": [], "error": str(exc)}
        tools_list: list[dict[str, Any]] = []
        registry = getattr(inst.harness, "tools", None)
        names = list(getattr(registry, "names", ()) or ())
        internal = getattr(registry, "_tools", {}) if registry is not None else {}
        for name in sorted(names):
            t = internal.get(name) if isinstance(internal, dict) else None
            desc = getattr(t, "description", "") or ""
            risk = getattr(getattr(t, "risk", None), "name", None) or str(getattr(t, "risk", "READ"))
            tools_list.append({
                "tool_id": name,
                "name": name,
                "description": desc.strip().splitlines()[0] if desc else "Registered harness tool",
                "risk_level": risk,
                "enabled": True,
            })
        return {"tools": tools_list, "agent": active}

    return r
