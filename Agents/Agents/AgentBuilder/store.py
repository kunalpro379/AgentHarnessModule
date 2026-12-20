"""Persistence for AgentBlueprint specs under .agents/agents/<name>/."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from Agents.Agents.AgentBuilder.spec import AgentBlueprint
from Agents.Paths import agents_dir


def _agent_dir(workspace: str | Path, name: str) -> Path:
    return agents_dir(workspace) / "agents" / name


def _spec_path(workspace: str | Path, name: str) -> Path:
    return _agent_dir(workspace, name) / "spec.json"


def save(blueprint: AgentBlueprint, workspace: str | Path) -> Path:
    bp = blueprint.validate()
    path = _spec_path(workspace, bp.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bp.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path


def load(name: str, workspace: str | Path) -> AgentBlueprint:
    path = _spec_path(workspace, name)
    if not path.is_file():
        raise FileNotFoundError(f"agent spec not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return AgentBlueprint.from_dict(data)


def list_all(workspace: str | Path) -> dict[str, AgentBlueprint]:
    root = agents_dir(workspace) / "agents"
    out: dict[str, AgentBlueprint] = {}
    if not root.is_dir():
        return out
    for child in sorted(root.iterdir()):
        spec = child / "spec.json"
        if not spec.is_file():
            continue
        try:
            bp = AgentBlueprint.from_dict(
                json.loads(spec.read_text(encoding="utf-8")))
            out[bp.name] = bp
        except Exception:
            continue
    return out


def delete(name: str, workspace: str | Path) -> bool:
    path = _spec_path(workspace, name)
    if not path.is_file():
        return False
    path.unlink()
    try:
        path.parent.rmdir()
    except OSError:
        pass
    return True
