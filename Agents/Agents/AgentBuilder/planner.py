"""NL description -> AgentBlueprint dict via the base model."""
from __future__ import annotations

import json
from typing import Any

from Agents.Agents.AgentBuilder.spec import (
    AgentBlueprint, known_tool_names, slugify)
from Agents.Agents.DesignPatterns._base import call_json


PLANNER_SYSTEM = """You are the Hyperflow AgentBuilder planner.
Convert the user's natural-language agent request into ONE strict JSON object
(an AgentBlueprint). No prose, no markdown fences.

Schema:
{
  "name": "short-kebab-name",
  "description": "one-line role",
  "mode": "agentic" | "single_shot" | "function",
  "system_prompt": "role instructions for the agent",
  "tools": ["tool_name", ...] or null,
  "preset": "minimal" | "full" | "small-model",
  "allow_edit": true|false,
  "max_steps": int|null,
  "memory": true|false,
  "sandbox": "local"|"docker"|"ssh"|null,
  "pattern": "" | "verification_loop" | "guardrails" | "human_checkpoint" | "chaining" | "routing" | "parallelization",
  "pattern_params": {},
  "skills": ["skill-name", ...],
  "function": "" (only for mode=function)
}

Rules:
- mode=agentic when the agent must use tools / multi-step work.
- mode=single_shot for one-answer tasks (summarize, classify, rewrite).
- mode=function ONLY if a deterministic transform suffices; set function to a
  dotted path or registry name.
- preset="full" only when file edits are needed; prefer "minimal".
- tools must be chosen ONLY from: __TOOLS__
- pattern only from the DesignPatterns catalog keys: __WRAPPERS__;
  leave "" for a plain harness run. Optional "pattern_params" tune it
  (e.g. {"agentic": true} lets sub-workers use the full Harness).
- max_steps between 5 and 60.
"""


def _planner_prompt(description: str) -> str:
    return (
        f"Agent request: {description}\n\n"
        "Return the AgentBlueprint JSON now."
    )


def plan_agent(description: str, model, workspace=None) -> dict[str, Any]:
    """NL -> blueprint dict. Raises ValueError on unparseable/invalid output."""
    from Agents.Agents.AgentBuilder.pattern_runner import (
        supported_pattern_keys)
    system = (PLANNER_SYSTEM
              .replace("__TOOLS__", ", ".join(sorted(known_tool_names())))
              .replace("__WRAPPERS__",
                       ", ".join(supported_pattern_keys())))
    raw = call_json(model, system, _planner_prompt(description))
    if not isinstance(raw, dict):
        raise ValueError("planner did not return a JSON object")
    data = dict(raw)
    if data.get("name"):
        data["name"] = slugify(str(data["name"]))
    bp = AgentBlueprint.from_dict(data)
    return bp.to_dict()


def fallback_blueprint(description: str, name: str | None = None) -> dict[str, Any]:
    """Deterministic blueprint when the planner call fails."""
    bp = AgentBlueprint(
        name=name or slugify(description[:48] or "agent"),
        description=description[:200],
        mode="agentic",
        system_prompt=(
            "You are a focused specialist agent. Complete the delegated task "
            "thoroughly and report concise results."),
        preset="minimal",
        max_steps=20,
    ).validate()
    return bp.to_dict()


def plan_agent_safe(description: str, model, workspace=None) -> dict[str, Any]:
    try:
        return plan_agent(description, model, workspace=workspace)
    except Exception:
        return fallback_blueprint(description)
