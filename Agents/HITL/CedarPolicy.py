from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.HITL.Policy import Decision


@dataclass
class PolicyRule:
    effect: str
    actions: list[str] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)
    arg_equals: dict[str, Any] = field(default_factory=dict)
    arg_prefix: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PolicyRule":
        return cls(
            effect=str(data.get("effect", "permit")).lower(),
            actions=list(data.get("actions") or ["*"]),
            resources=list(data.get("resources") or ["*"]),
            arg_equals=dict(data.get("arg_equals") or {}),
            arg_prefix=dict(data.get("arg_prefix") or {}),
        )

    def matches_action(self, name: str) -> bool:
        return any(fnmatch.fnmatch(name, pat) for pat in self.actions)

    def matches_resource(self, resource: str) -> bool:
        if not self.resources or self.resources == ["*"]:
            return True
        return any(fnmatch.fnmatch(resource or "", pat)
                   for pat in self.resources)

    def matches_args(self, arguments: dict) -> bool:
        for key, want in self.arg_equals.items():
            if arguments.get(key) != want:
                return False
        for key, prefix in self.arg_prefix.items():
            if not str(arguments.get(key, "")).startswith(prefix):
                return False
        return True


def _resource_of(name: str, arguments: dict) -> str:
    for key in ("path", "file", "command", "cmd", "url", "query", "pattern"):
        if arguments.get(key):
            return str(arguments[key])
    return name


class CedarPolicy:
    """Lightweight Cedar-style authorization: permit/forbid rules evaluated
    per tool call. Forbid always wins over permit."""

    def __init__(self, rules: list[PolicyRule | dict] | None = None,
                 path: str | Path | None = None) -> None:
        self.rules: list[PolicyRule] = [
            r if isinstance(r, PolicyRule) else PolicyRule.from_dict(r)
            for r in (rules or [])]
        if path:
            self.load(path)

    def load(self, path: str | Path) -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        raw = data.get("policies", data if isinstance(data, list) else [])
        self.rules.extend(PolicyRule.from_dict(r) for r in raw
                          if isinstance(r, dict))

    def evaluate(self, name: str, arguments: dict, risk: Risk) -> bool | None:
        resource = _resource_of(name, arguments or {})
        verdict: bool | None = None
        for rule in self.rules:
            if not rule.matches_action(name):
                continue
            if not rule.matches_resource(resource):
                continue
            if not rule.matches_args(arguments or {}):
                continue
            if rule.effect == "forbid":
                return False
            if rule.effect == "permit":
                verdict = True
        return verdict


def load_authorization_policies(workspace) -> list["CedarPolicy"]:
    """Load CedarPolicy rules from <state_dir>/policies.json if present."""
    from Agents.Paths import state_dir
    path = state_dir(workspace) / "policies.json"
    if not path.exists():
        return []
    try:
        policy = CedarPolicy(path=path)
    except Exception:
        return []
    return [policy] if policy.rules else []
