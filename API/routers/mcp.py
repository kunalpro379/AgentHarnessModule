from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from API.deps import _BUILT_AGENTS, _load_active_config_dict, _save_active_config_dict


def mcp_router() -> APIRouter:
    r = APIRouter(prefix="/v1/mcp", tags=["mcp"])

    @r.get("/servers")
    async def list_mcp_servers():
        cfg = _load_active_config_dict()
        servers = list((cfg.get("tools") or {}).get("mcp_servers") or [])
        return {
            "servers": [
                {
                    "name": s.get("name", ""),
                    "command": s.get("command") or [],
                    "args": s.get("args") or [],
                    "url": s.get("url"),
                    "env": list((s.get("env") or {}).keys()),
                    "configured": bool(s.get("url") or s.get("command")),
                    "enabled": True,
                }
                for s in servers
                if isinstance(s, dict)
            ]
        }

    @r.post("/servers")
    async def attach_mcp(body: dict[str, Any]):
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Server name is required.")
        cfg = _load_active_config_dict()
        tools_cfg = dict(cfg.get("tools") or {})
        servers = [s for s in (tools_cfg.get("mcp_servers") or []) if isinstance(s, dict) and s.get("name") != name]
        cmd = body.get("command") or []
        if isinstance(cmd, str):
            cmd = [c for c in cmd.split() if c]
        servers.append({
            "name": name,
            "command": cmd,
            "args": list(body.get("args") or []),
            "env": dict(body.get("env") or {}),
            "url": body.get("url") or None,
        })
        tools_cfg["mcp_servers"] = servers
        cfg["tools"] = tools_cfg
        _save_active_config_dict(cfg)
        _BUILT_AGENTS.clear()
        return {"attached": name, "servers": servers}

    @r.delete("/servers/{name}")
    async def detach_mcp(name: str):
        cfg = _load_active_config_dict()
        tools_cfg = dict(cfg.get("tools") or {})
        servers = list(tools_cfg.get("mcp_servers") or [])
        kept = [s for s in servers if isinstance(s, dict) and s.get("name") != name]
        if len(kept) == len(servers):
            raise HTTPException(status_code=404, detail=f"MCP server not found: {name}")
        tools_cfg["mcp_servers"] = kept
        cfg["tools"] = tools_cfg
        _save_active_config_dict(cfg)
        _BUILT_AGENTS.clear()
        return {"detached": name, "servers": kept}

    return r
