"""Self-creating and self-improving agent registry + tools."""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from Agents.Tools.BaseTool import ToolOutput

_LOCK = threading.Lock()
_STORE_PATH = Path(".agents") / "custom_agents.json"


def _read_store() -> list[dict[str, Any]]:
    if not _STORE_PATH.exists():
        return []
    try:
        data = json.loads(_STORE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_store(items: list[dict[str, Any]]) -> None:
    _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STORE_PATH.write_text(json.dumps(items, indent=2, default=str), encoding="utf-8")


def list_custom_agents(user_id: str | None = None, include_global: bool = True) -> list[dict[str, Any]]:
    with _LOCK:
        items = _read_store()
    if user_id is None:
        return items
    return [
        a for a in items
        if (include_global and a.get("scope", "global") == "global") or a.get("owner_user_id") == user_id
    ]


def get_custom_agent(agent_id: str) -> dict[str, Any] | None:
    with _LOCK:
        for a in _read_store():
            if a.get("id") == agent_id or a.get("name") == agent_id:
                return a
    return None


def create_custom_agent(
    *,
    name: str,
    role: str,
    system_prompt: str = "",
    prompt_id: str = "",
    skills: list[str] | None = None,
    architecture: str = "swarm",
    tools: list[str] | None = None,
    workflows: list[str] | None = None,
    mcp_servers: list[str] | None = None,
    patterns: list[str] | None = None,
    model: str | None = None,
    temperature: float = 0.2,
    scope: str = "global",
    owner_user_id: str = "default",
    created_by: str = "user",
) -> dict[str, Any]:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Agent name is required.")
    slug = "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in clean_name.lower()).strip("-") or f"agent-{uuid.uuid4().hex[:6]}"
    now = time.time()
    rec: dict[str, Any] = {
        "id": f"{slug}-{uuid.uuid4().hex[:4]}",
        "name": clean_name,
        "role": role.strip() or "General-purpose specialist agent",
        "system_prompt": system_prompt.strip() or f"You are {clean_name}. Role: {role.strip() or 'General-purpose specialist'}.",
        "prompt_id": prompt_id.strip(),
        "skills": list(skills or []),
        "architecture": (architecture or "swarm").strip().lower(),
        "tools": list(tools or []),
        "workflows": list(workflows or []),
        "mcp_servers": list(mcp_servers or []),
        "patterns": list(patterns or ["react", "reflection"]),
        "model": model,
        "temperature": float(temperature),
        "scope": scope if scope in ("global", "user") else "global",
        "owner_user_id": owner_user_id,
        "created_by": created_by,
        "version": 1,
        "lessons_learned": [],
        "feedback": [],
        "changelog": [{"version": 1, "note": f"Created by {created_by}", "at": now}],
        "created_at": now,
        "updated_at": now,
    }
    with _LOCK:
        items = _read_store()
        items.append(rec)
        _write_store(items)
    return rec


def improve_custom_agent(
    agent_id: str,
    *,
    lesson: str,
    prompt_patch: str | None = None,
    architecture: str | None = None,
    tools: list[str] | None = None,
    workflows: list[str] | None = None,
    patterns: list[str] | None = None,
    temperature: float | None = None,
    improved_by: str = "agent",
) -> dict[str, Any]:
    with _LOCK:
        items = _read_store()
        target = next((a for a in items if a.get("id") == agent_id or a.get("name") == agent_id), None)
        if target is None:
            raise KeyError(f"Custom agent not found: {agent_id}")
        now = time.time()
        next_ver = int(target.get("version") or 1) + 1
        target["version"] = next_ver
        if lesson.strip():
            target.setdefault("lessons_learned", []).append({"text": lesson.strip(), "by": improved_by, "at": now})
            target["system_prompt"] = (target.get("system_prompt") or "") + f"\n\n[Lesson v{next_ver}] {lesson.strip()}"
        if prompt_patch:
            target["system_prompt"] = prompt_patch.strip()
        if architecture:
            target["architecture"] = architecture.strip().lower()
        if tools is not None:
            target["tools"] = list(tools)
        if workflows is not None:
            target["workflows"] = list(workflows)
        if patterns is not None:
            target["patterns"] = list(patterns)
        if temperature is not None:
            target["temperature"] = float(temperature)
        target.setdefault("changelog", []).append({"version": next_ver, "note": lesson.strip() or "Updated config", "by": improved_by, "at": now})
        target["updated_at"] = now
        _write_store(items)
        return target


def record_agent_feedback(agent_id: str, *, rating: int, note: str = "", task: str = "", user_id: str = "default") -> dict[str, Any]:
    with _LOCK:
        items = _read_store()
        target = next((a for a in items if a.get("id") == agent_id or a.get("name") == agent_id), None)
        if target is None:
            raise KeyError(f"Custom agent not found: {agent_id}")
        fb = {"rating": max(1, min(5, int(rating))), "note": note.strip(), "task": task.strip(), "user_id": user_id, "at": time.time()}
        target.setdefault("feedback", []).append(fb)
        target["updated_at"] = time.time()
        _write_store(items)
        return target


def delete_custom_agent(agent_id: str) -> bool:
    with _LOCK:
        items = _read_store()
        kept = [a for a in items if a.get("id") != agent_id and a.get("name") != agent_id]
        if len(kept) == len(items):
            return False
        _write_store(kept)
        return True


def register_self_creating_tools(harness: Any, user_id: str = "default") -> None:
    """Give an agent harness tools to create/improve agents and spawn dynamic swarms."""
    from Agents.HITL.Permission import Risk
    from Agents.MultiAgents.Architectures import list_architectures, run_architecture

    def list_multi_agent_architectures() -> ToolOutput:
        """List all available multi-agent architectures (swarm, hierarchical, sequential, parallel, debate, reflection, graph, network, deep_agents, pipeline, router, adaptive)."""
        return ToolOutput(json.dumps(list_architectures(), indent=2))

    def list_saved_agents() -> ToolOutput:
        """List all self-created and custom specialist agents available to this user."""
        return ToolOutput(json.dumps(list_custom_agents(user_id=user_id), indent=2))

    def create_agent(
        name: str,
        role: str,
        system_prompt: str = "",
        prompt_id: str = "",
        skills: str = "",
        architecture: str = "swarm",
        workflows: str = "",
        tools: str = "",
    ) -> ToolOutput:
        """Create and persist a new specialist agent that can be reused or spawned in swarms.

        Args:
            name: Short unique name for the new agent (e.g. 'vpn-engineer').
            role: Concise description of what this agent specializes in.
            system_prompt: Detailed instructions for the new agent.
            prompt_id: Optional lazy-loaded prompt ID from search_prompts (e.g. 'coding/cli-agents/terminal-engineer').
            skills: Optional comma-separated skill IDs/names from search_skills.
            architecture: Multi-agent architecture (swarm, hierarchical, sequential, parallel, router, debate, reflection, graph, network, deep_agents, pipeline, adaptive).
            workflows: Comma-separated workflow IDs to bind.
            tools: Comma-separated tool names to prefer.
        """
        wf_list = [x.strip() for x in workflows.split(",") if x.strip()]
        tool_list = [x.strip() for x in tools.split(",") if x.strip()]
        skill_list = [x.strip() for x in skills.split(",") if x.strip()]
        try:
            rec = create_custom_agent(
                name=name,
                role=role,
                system_prompt=system_prompt,
                prompt_id=prompt_id,
                skills=skill_list,
                architecture=architecture,
                workflows=wf_list,
                tools=tool_list,
                owner_user_id=user_id,
                created_by="agent",
            )
            return ToolOutput(json.dumps({"created": rec}, indent=2))
        except Exception as exc:
            return ToolOutput(f"Failed to create agent: {exc}", is_error=True)

    def improve_agent(agent_id: str, lesson: str, architecture: str = "") -> ToolOutput:
        """Self-improve an existing custom agent by recording a lesson learned and upgrading its prompt/version.

        Args:
            agent_id: ID or name of the custom agent.
            lesson: Specific improvement or rule learned from execution/feedback.
            architecture: Optional new default multi-agent architecture.
        """
        try:
            rec = improve_custom_agent(
                agent_id,
                lesson=lesson,
                architecture=architecture or None,
                improved_by="agent",
            )
            return ToolOutput(json.dumps({"improved": rec}, indent=2))
        except Exception as exc:
            return ToolOutput(f"Failed to improve agent: {exc}", is_error=True)

    def spawn_dynamic_swarm(
        task: str,
        architecture: str = "adaptive",
        agents_json: str = "",
        name: str = "dynamic-swarm",
    ) -> ToolOutput:
        """Dynamically spawn a multi-agent swarm using any supported architecture to complete a task.

        Args:
            task: Full task description for the swarm.
            architecture: One of swarm, hierarchical, sequential, parallel, router, debate, reflection, graph, network, deep_agents, pipeline, adaptive.
            agents_json: Optional JSON list of agents [{"name": "...", "role": "..."}]. If omitted, uses saved custom agents or sensible defaults.
            name: Friendly name for this swarm run.
        """
        if not str(task or "").strip():
            return ToolOutput("task must not be empty", is_error=True)
        parsed: list[dict[str, Any]] = []
        if agents_json.strip():
            try:
                raw = json.loads(agents_json)
                if isinstance(raw, list):
                    parsed = [a for a in raw if isinstance(a, dict)]
            except Exception as exc:
                return ToolOutput(f"Invalid agents_json: {exc}", is_error=True)
        if not parsed:
            saved = list_custom_agents(user_id=user_id)
            parsed = [{"name": a["name"], "role": a["role"]} for a in saved[:5]]
        res = run_architecture(harness, architecture, task, parsed, name=name, user_id=user_id)
        return ToolOutput(json.dumps({
            "run_id": res["id"],
            "architecture": res["architecture"],
            "state": res["state"],
            "agents": res["agents"],
            "final_output": res["final_output"],
            "error": res["error"],
        }, indent=2))

    harness.tools.register(list_multi_agent_architectures, name="list_multi_agent_architectures", risk=Risk.READ)
    harness.tools.register(list_saved_agents, name="list_custom_agents", risk=Risk.READ)
    harness.tools.register(create_agent, name="create_agent", risk=Risk.WORKSPACE_WRITE)
    harness.tools.register(improve_agent, name="improve_agent", risk=Risk.WORKSPACE_WRITE)
    harness.tools.register(spawn_dynamic_swarm, name="spawn_dynamic_swarm", risk=Risk.WORKSPACE_WRITE)
