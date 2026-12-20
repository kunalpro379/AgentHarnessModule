from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_ALLOWED_KEYS = {
    "model", "workspace", "preset", "max_steps", "context_budget",
    "compact_to", "keep_recent_turns", "model_retries", "sandbox",
    "sandbox_image", "auto_approve", "deny_above", "interactive",
    "memory", "memory_path", "allow_delegate", "background_tasks",
    "multi_agent", "agent_roster", "agent_to_agent_com_endpoints", "instructions",
    "prompt", "tools", "plugins", "skills",
}

_AGENT_CONFIG_FIELDS = {
    "preset", "max_steps", "context_budget", "compact_to",
    "keep_recent_turns", "model_retries", "sandbox", "sandbox_image",
    "auto_approve", "deny_above", "interactive", "memory", "memory_path",
    "allow_delegate", "background_tasks", "multi_agent", "agent_roster",
    "agent_to_agent_com_endpoints",
}


def load_agent_config(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("agent config must be a JSON object")
    return normalize_agent_config(data)


def normalize_agent_config(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key not in _ALLOWED_KEYS:
            continue
        if isinstance(value, (str, int, float, bool, list, dict)) \
                or value is None:
            out[key] = value
    if "prompt" in out and "instructions" not in out:
        out["instructions"] = out.pop("prompt")
    return out


def agent_from_config(config_path: str | Path, **overrides: Any):
    """Build a Harness from a JSON agent config file."""
    from Agents.Agents.AgentConfig import AgentConfig
    from Agents.HarnessBuilder import build_harness

    data = load_agent_config(config_path)
    data.update({k: v for k, v in overrides.items() if v is not None})

    workspace = data.get("workspace")
    if not workspace:
        raise ValueError("agent config requires 'workspace'")

    model = data.get("model")
    model_kw: dict[str, Any] = {}
    if isinstance(model, str):
        model_kw["model_name"] = model
    elif model is not None:
        model_kw["model"] = model

    agent_fields = {k: v for k, v in data.items()
                    if k in _AGENT_CONFIG_FIELDS}
    config = AgentConfig(**agent_fields) if agent_fields else None

    extra = {k: v for k, v in data.items() if k in ("tools", "plugins")}
    return build_harness(workspace=Path(workspace), config=config,
                         **model_kw, **extra)
