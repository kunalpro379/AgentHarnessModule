"""Shared API dependencies, config helpers, and agent/user store utilities."""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import Request

if TYPE_CHECKING:
    from Agents.facade import AgentVerse

_BUILT_AGENTS: dict[str, Any] = {}


def _av(request: Request) -> "AgentVerse":
    """Dependency: resolve facade from app container."""
    ...


def _active_config_path() -> Path:
    return Path("agentverse.config.json")


def _load_active_config_dict() -> dict[str, Any]:
    from Agents.Builder.config import AgentVerseConfig

    cfg_path = _active_config_path()
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            return AgentVerseConfig(**data).to_dict()
        except Exception:
            pass
    example = Path("agentverse.example.yaml")
    if example.exists():
        try:
            return AgentVerseConfig.from_yaml(str(example)).to_dict()
        except Exception:
            pass
    return AgentVerseConfig().to_dict()


def _save_active_config_dict(raw: dict[str, Any]) -> dict[str, Any]:
    from Agents.Builder.config import AgentVerseConfig

    validated = AgentVerseConfig(**raw).to_dict()
    _active_config_path().write_text(json.dumps(validated, indent=2, default=str), encoding="utf-8")
    return validated


def _resolve_user_id(request: Request | None) -> str:
    """Resolve authenticated user_id from cookie/Bearer token, or 'default'."""
    if request is None:
        return "default"
    try:
        from Webserver.Platform import get_platform
        from Webserver.Routes.platform_routes import COOKIE

        auth = request.headers.get("authorization", "")
        tok = auth[7:].strip() if auth.lower().startswith("bearer ") else request.cookies.get(COOKIE)
        if tok:
            p = get_platform().auth.resolve(tok)
            return str(p.user_id)
    except Exception:
        pass
    return "default"


def _execution_prompt(
    prompt: str,
    mode: str,
    delegation_available: bool,
    team_agents: list[str] | None = None,
    can_plan: bool = False,
) -> str:
    formatting = (
        "Present the answer in clear Markdown: use a concise heading when helpful, "
        "short paragraphs, and bullets or numbered steps for options and instructions. "
        "Make follow-up questions easy to scan. Avoid an unstructured wall of text."
    )
    planning = (
        "If the request needs more than one step, first call update_plan with the steps "
        "you intend to take, and call it again to mark steps done as you finish them. "
        "Before each tool call, state in one or two sentences what you are about to do and why."
        if can_plan
        else ""
    )
    if mode == "direct":
        orchestration = (
            "Execution mode: Direct. Handle the request yourself; do not delegate or "
            "spawn other agents."
        )
    elif delegation_available:
        team = ""
        if team_agents:
            team = (
                f" A configured agent team is available ({', '.join(team_agents)}): use "
                "run_team_swarm with a complete task description when the request fits "
                "their roles."
            )
        orchestration = (
            "Execution mode: Agent team. For requests with independent research or "
            "multi-step work, use run_deep_agents to delegate concrete, non-overlapping "
            f"tasks, then synthesize the results.{team} Do not spawn workers for simple "
            "requests that do not benefit from parallel work, and never claim a worker was "
            "spawned unless the tool actually ran. If you do not delegate, briefly explain why."
        )
    else:
        orchestration = (
            "Execution mode: Agent team. Delegation tools are not enabled for this agent, "
            "so work directly and briefly disclose that no workers could be spawned."
        )
    return "\n".join(p for p in (f"{prompt}\n\n{orchestration}", planning, formatting) if p)


def _user_store_dir(user_id: str) -> Path:
    safe = "".join(c for c in user_id if c.isalnum() or c in ("-", "_")) or "default"
    d = Path(".agents") / "users" / safe
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_user_threads(user_id: str) -> list[dict[str, Any]]:
    p = _user_store_dir(user_id) / "threads.json"
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_user_threads(user_id: str, threads: list[dict[str, Any]]) -> None:
    p = _user_store_dir(user_id) / "threads.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(threads, indent=2, default=str), encoding="utf-8")


def _get_or_build_agent(agent_id: str, user_id: str = "default"):
    from Agents.Builder import AgentVerseBuilder

    cache_key = f"{agent_id}:{user_id}"
    if cache_key in _BUILT_AGENTS and _BUILT_AGENTS[cache_key].harness is not None:
        return _BUILT_AGENTS[cache_key]
    cfg = _load_active_config_dict()
    mem = dict(cfg.get("memory") or {})
    if not mem.get("session_id"):
        mem["session_id"] = f"user-{user_id}"
    if not mem.get("path"):
        mem["path"] = str(_user_store_dir(user_id) / "memory")
    cfg["memory"] = mem
    instance = AgentVerseBuilder(cfg).build()
    _BUILT_AGENTS[cache_key] = instance
    if user_id == "default":
        _BUILT_AGENTS[agent_id] = instance
    return instance
