"""Persistence for WorkflowSpec under .agents/automations/."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from Agents.Agents.AutomationBuilder.workflow_spec import WorkflowSpec
from Agents.Paths import agents_dir


def _auto_path(workspace: str | Path, name: str) -> Path:
    return agents_dir(workspace) / "automations" / f"{name}.json"


def save(spec: WorkflowSpec, workspace: str | Path) -> Path:
    spec.validate()
    path = _auto_path(workspace, spec.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_state: dict[str, Any] = {}
    if path.is_file():
        try:
            existing_state = dict(
                json.loads(path.read_text(encoding="utf-8")).get("state") or {})
        except Exception:
            existing_state = {}
    payload = spec.to_dict()
    payload["state"] = existing_state
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def load(name: str, workspace: str | Path) -> WorkflowSpec:
    path = _auto_path(workspace, name)
    if not path.is_file():
        raise FileNotFoundError(f"automation not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("state", None)
    return WorkflowSpec.from_dict(data)


def load_raw(name: str, workspace: str | Path) -> dict[str, Any]:
    path = _auto_path(workspace, name)
    if not path.is_file():
        raise FileNotFoundError(f"automation not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def list_all(workspace: str | Path) -> dict[str, WorkflowSpec]:
    root = agents_dir(workspace) / "automations"
    out: dict[str, WorkflowSpec] = {}
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            data.pop("state", None)
            spec = WorkflowSpec.from_dict(data)
            out[spec.name] = spec
        except Exception:
            continue
    return out


def touch_state(name: str, workspace: str | Path, **fields: Any) -> None:
    path = _auto_path(workspace, name)
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    state = dict(data.get("state") or {})
    state.update(fields)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    data["state"] = state
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def get_state(name: str, workspace: str | Path) -> dict[str, Any]:
    try:
        return dict(load_raw(name, workspace).get("state") or {})
    except Exception:
        return {}


def delete(name: str, workspace: str | Path) -> bool:
    path = _auto_path(workspace, name)
    if not path.is_file():
        return False
    path.unlink()
    return True
