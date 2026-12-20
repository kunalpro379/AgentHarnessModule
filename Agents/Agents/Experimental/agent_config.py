from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from Agents.Agents.AgentConfig import AgentConfig

AGENT_CONFIG_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": ["string", "null"]},
        "model": {"type": ["string", "null"]},
        "prompt": {"type": ["string", "null"]},
        "tools": {"type": "array", "items": {"type": "string"}},
        "preset": {"type": ["string", "null"]},
        "max_steps": {"type": ["integer", "null"]},
        "workspace": {"type": ["string", "null"]},
    },
    "additionalProperties": False,
}

_ALLOWED_KEYS = set(AGENT_CONFIG_SCHEMA["properties"].keys())


def _validate(config: dict[str, Any]) -> None:
    unknown = set(config.keys()) - _ALLOWED_KEYS
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    for key, spec in AGENT_CONFIG_SCHEMA["properties"].items():
        if key not in config or config[key] is None:
            continue
        value = config[key]
        types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
        py_types = {"string": str, "integer": int, "array": list, "null": type(None)}
        if not any(isinstance(value, py_types[t]) and not (t == "integer" and isinstance(value, bool))
                   for t in types if t in py_types):
            raise ValueError(f"config key {key!r} has invalid type")


def load_config(config: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(config, str):
        path = config[7:] if config.startswith("file://") else config
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"configuration file not found: {path}")
        data = json.loads(p.read_text(encoding="utf-8"))
    elif isinstance(config, dict):
        data = dict(config)
    else:
        raise ValueError("config must be a file path or dictionary")
    if not isinstance(data, dict):
        raise ValueError("config must be a JSON object")
    _validate(data)
    return {k: v for k, v in data.items() if v is not None}


def config_to_agent_config(config: str | dict[str, Any],
                           **overrides: Any) -> AgentConfig:
    """Build an AgentConfig from a JSON file/dict (strands experimental port)."""
    data = load_config(config)
    data.update({k: v for k, v in overrides.items() if v is not None})
    kwargs: dict[str, Any] = {}
    if data.get("max_steps") is not None:
        kwargs["max_steps"] = int(data["max_steps"])
    if data.get("preset"):
        kwargs["preset"] = str(data["preset"])
    return AgentConfig(**kwargs)


def config_to_harness_kwargs(config: str | dict[str, Any],
                             workspace: str | Path,
                             **overrides: Any) -> dict[str, Any]:
    """Return kwargs suitable for Harness(...) from a config file/dict."""
    data = load_config(config)
    data.update({k: v for k, v in overrides.items() if v is not None})
    return {
        "workspace": str(data.get("workspace") or workspace),
        "config": config_to_agent_config(data),
        "system_prompt": data.get("prompt") or "",
        "model_kind": data.get("model"),
        "tool_names": list(data.get("tools") or []),
        "agent_name": data.get("name"),
    }
