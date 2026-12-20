"""WorkflowSpec: validated, serializable automation graph definition."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
NODE_TYPES = ("agent", "llm", "function")
_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip()).strip("-_").lower()
    return slug[:64] or "automation"


@dataclass
class NodeSpec:
    id: str
    type: str = "agent"
    task: str = ""
    agent: str | dict[str, Any] = ""
    prompt: str = ""
    function: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    preset: str | None = None
    max_steps: int | None = None
    workspace: str | None = None
    sandbox: str | None = None
    pattern: str = ""
    pattern_params: dict[str, Any] = field(default_factory=dict)
    join: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "type": self.type, "task": self.task,
            "agent": self.agent, "prompt": self.prompt,
            "function": self.function, "params": dict(self.params),
            "preset": self.preset, "max_steps": self.max_steps,
            "workspace": self.workspace, "sandbox": self.sandbox,
            "pattern": self.pattern,
            "pattern_params": dict(self.pattern_params),
            "join": self.join,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NodeSpec":
        known = set(cls.__dataclass_fields__)
        node = cls(**{k: v for k, v in (data or {}).items() if k in known})
        node.id = str(node.id or "").strip()
        if not _ID_RE.match(node.id):
            raise ValueError(f"invalid node id {node.id!r}")
        node.type = str(node.type or "agent").strip().lower()
        if node.type not in NODE_TYPES:
            raise ValueError(f"node {node.id!r}: type must be one of {NODE_TYPES}")
        if node.type == "agent" and not node.agent:
            raise ValueError(f"node {node.id!r}: agent nodes need 'agent'")
        if node.type == "function" and not node.function:
            raise ValueError(f"node {node.id!r}: function nodes need 'function'")
        if node.max_steps is not None:
            node.max_steps = max(1, int(node.max_steps))
        if not isinstance(node.pattern_params, dict):
            node.pattern_params = {}
        node.join = bool(node.join)
        return node


@dataclass
class EdgeSpec:
    from_: str
    to: str
    condition: str = "always"

    def to_dict(self) -> dict[str, Any]:
        return {"from": self.from_, "to": self.to,
                "condition": self.condition or "always"}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EdgeSpec":
        return cls(
            from_=str(data.get("from") or data.get("from_") or ""),
            to=str(data.get("to") or ""),
            condition=str(data.get("condition") or "always"),
        )


def valid_condition(cond: str) -> bool:
    c = (cond or "always").strip().lower()
    return c == "always" or c.startswith("contains:") \
        or c.startswith("not_contains:")


@dataclass
class WorkflowSpec:
    name: str
    description: str = ""
    input: str = ""
    nodes: list[NodeSpec] = field(default_factory=list)
    edges: list[EdgeSpec] = field(default_factory=list)
    output: str = ""
    schedule: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "WorkflowSpec":
        self.name = slugify(self.name)
        if not _NAME_RE.match(self.name or ""):
            raise ValueError(
                f"invalid automation name {self.name!r}; use letters, digits, '-' or '_'")
        if not self.nodes:
            raise ValueError("workflow needs at least one node")
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids")
        id_set = set(ids)
        for e in self.edges:
            if e.from_ not in id_set or e.to not in id_set:
                raise ValueError(
                    f"edge {e.from_}->{e.to} references unknown node")
            if not valid_condition(e.condition):
                raise ValueError(
                    f"edge {e.from_}->{e.to}: bad condition {e.condition!r}")
        if self.output and self.output not in id_set:
            raise ValueError(f"output node {self.output!r} not found")
        sched = self.schedule or {}
        if sched.get("enabled"):
            try:
                interval = int(sched.get("interval_seconds", 0))
            except (TypeError, ValueError):
                interval = 0
            if interval <= 0:
                raise ValueError(
                    "schedule.enabled requires interval_seconds > 0")
        return self

    def sink_node(self) -> str:
        """Node with no outgoing edges (default output)."""
        targets = {e.from_ for e in self.edges}
        sinks = [n.id for n in self.nodes if n.id not in targets]
        return sinks[-1] if sinks else self.nodes[-1].id

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input": self.input,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "output": self.output,
            "schedule": dict(self.schedule),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkflowSpec":
        if not isinstance(data, dict):
            raise ValueError("workflow spec must be a dict")
        nodes = [NodeSpec.from_dict(n) for n in (data.get("nodes") or [])]
        edges = [EdgeSpec.from_dict(e) for e in (data.get("edges") or [])]
        spec = cls(
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""),
            input=str(data.get("input") or ""),
            nodes=nodes,
            edges=edges,
            output=str(data.get("output") or ""),
            schedule=dict(data.get("schedule") or {}),
        )
        return spec.validate()
