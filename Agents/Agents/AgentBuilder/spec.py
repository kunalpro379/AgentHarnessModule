"""AgentBlueprint: validated, serializable spec for a buildable sub-agent."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
MODES = ("agentic", "single_shot", "function")


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-_").lower()
    return slug[:64] or "agent"


@dataclass
class AgentBlueprint:
    name: str
    description: str = ""
    mode: str = "agentic"
    system_prompt: str = ""
    tools: list[str] | None = None
    preset: str = "minimal"
    allow_edit: bool = False
    max_steps: int | None = None
    memory: bool = False
    sandbox: str | None = None
    sandbox_image: str = "python:3.12-slim"
    auto_approve: str = "workspace_write"
    deny_above: str = "dangerous"
    skills: list[str] = field(default_factory=list)
    pattern: str = ""
    pattern_params: dict[str, Any] = field(default_factory=dict)
    function: str = ""
    workspace: str | None = None

    def validate(self) -> "AgentBlueprint":
        self.name = slugify(self.name)
        if not _NAME_RE.match(self.name or ""):
            raise ValueError(
                f"invalid agent name {self.name!r}; use letters, digits, '-' or '_'")
        self.mode = str(self.mode or "agentic").strip().lower()
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {self.mode!r}")
        if self.mode == "function" and not self.function:
            raise ValueError("mode='function' requires a 'function' dotted path")
        if self.mode == "single_shot" and self.tools:
            # single_shot makes exactly one tool-less model call; a spec that
            # lists tools needs the agentic Harness loop to execute them.
            self.mode = "agentic"
        if self.tools is not None:
            self.tools = [str(t) for t in self.tools if str(t).strip()]
        if self.allow_edit and self.preset == "minimal":
            self.preset = "full"
        if self.max_steps is not None:
            self.max_steps = max(1, int(self.max_steps))
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "mode": self.mode,
            "system_prompt": self.system_prompt,
            "tools": self.tools,
            "preset": self.preset,
            "allow_edit": self.allow_edit,
            "max_steps": self.max_steps,
            "memory": self.memory,
            "sandbox": self.sandbox,
            "sandbox_image": self.sandbox_image,
            "auto_approve": self.auto_approve,
            "deny_above": self.deny_above,
            "skills": list(self.skills),
            "pattern": self.pattern,
            "pattern_params": dict(self.pattern_params),
            "function": self.function,
            "workspace": self.workspace,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentBlueprint":
        if not isinstance(data, dict):
            raise ValueError("blueprint must be a dict")
        known = set(cls.__dataclass_fields__)
        bp = cls(**{k: v for k, v in data.items() if k in known})
        return bp.validate()


def known_tool_names() -> set[str]:
    """Builtin tool names + vended skill/memory tools (MCP names are runtime-only)."""
    try:
        from Agents.Tools.Toolset import all_tool_names
        names = set(all_tool_names())
    except Exception:
        names = set()
    names.update({
        "delegate", "run_swarm", "run_agent_graph", "run_deep_agents",
        "update_checklist", "agent_directory", "message_agent",
        "load_skill", "find_skills", "install_skill",
        "remember", "recall", "forget", "past_runs",
        "store_memory", "search_memory", "drop_memory",
        "update_plan", "HyperflowProgrammer", "__ask_human__",
    })
    return names
