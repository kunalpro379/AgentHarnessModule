"""API route registration — backward-compatible barrel module.

Routers now live in `API/routers/` (one module per resource) and shared
runtime helpers live in `API/deps.py`.
"""
from __future__ import annotations

from API.deps import (
    _BUILT_AGENTS,
    _active_config_path,
    _av,
    _execution_prompt,
    _get_or_build_agent,
    _load_active_config_dict,
    _load_user_threads,
    _resolve_user_id,
    _save_active_config_dict,
    _save_user_threads,
    _user_store_dir,
)
from API.routers import (
    ALL_ROUTERS,
    agents_router,
    builder_router,
    connectors_router,
    health_router,
    mcp_router,
    observability_router,
    prompts_router,
    rag_router,
    skills_router,
    swarm_router,
    tools_router,
    user_workspace_router,
    workflows_router,
)

__all__ = [
    "ALL_ROUTERS",
    "_BUILT_AGENTS",
    "_active_config_path",
    "_av",
    "_execution_prompt",
    "_get_or_build_agent",
    "_load_active_config_dict",
    "_load_user_threads",
    "_resolve_user_id",
    "_save_active_config_dict",
    "_save_user_threads",
    "_user_store_dir",
    "agents_router",
    "builder_router",
    "connectors_router",
    "health_router",
    "mcp_router",
    "observability_router",
    "prompts_router",
    "rag_router",
    "skills_router",
    "swarm_router",
    "tools_router",
    "user_workspace_router",
    "workflows_router",
]
