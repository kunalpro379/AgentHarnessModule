"""WorkflowRegistry — catalog of every runnable workflow.

Each workflow lives in its own folder under `Workflows/Flows/<name>/`
and registers a `WorkflowSpec` here: graph builder + prompt refs +
trigger metadata. The registry is what `ContextBuilder` queries to
decide "kab kya kaise run hoga" for a given agent/intent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Literal

if TYPE_CHECKING:
    from Workflows.Core.builder import WorkflowBuilder
    from Workflows.Core.graph import WorkflowGraph


@dataclass
class WorkflowSpec:
    """Declarative entry for one workflow in the registry."""

    workflow_id: str
    name: str
    builder: Callable[[], "WorkflowBuilder | WorkflowGraph"] | None = None
    prompt_refs: list[str] = field(default_factory=list)  # PromptRegistry keys
    triggers: list[str] = field(default_factory=list)     # intent/event keys
    priority: int = 0                                     # higher = preferred
    description: str = ""
    tags: list[str] = field(default_factory=list)
    execution_mode: Literal["graph", "agent"] = "graph"


class WorkflowRegistry:
    """In-memory registry. Flows self-register at import/boot time."""

    def __init__(self) -> None:
        self._specs: dict[str, WorkflowSpec] = {}

    # ---- registration -----------------------------------------------------
    def register(self, spec: WorkflowSpec) -> None:
        if spec.workflow_id in self._specs:
            raise ValueError(f"workflow already registered: {spec.workflow_id}")
        self._specs[spec.workflow_id] = spec

    def unregister(self, workflow_id: str) -> None:
        self._specs.pop(workflow_id, None)

    # ---- lookup -------------------------------------------------------------
    def get(self, workflow_id: str) -> WorkflowSpec:
        return self._specs[workflow_id]

    def has(self, workflow_id: str) -> bool:
        return workflow_id in self._specs

    def list(self, tag: str | None = None) -> list[WorkflowSpec]:
        specs = list(self._specs.values())
        if tag:
            specs = [s for s in specs if tag in s.tags]
        return sorted(specs, key=lambda s: (-s.priority, s.workflow_id))

    def match(self, intent: str) -> list[WorkflowSpec]:
        """Specs whose triggers match the given intent/event key."""
        return [s for s in self.list() if intent in s.triggers]

    def build(self, workflow_id: str) -> "WorkflowGraph":
        """Instantiate the graph for a registered workflow.

        `spec.builder` may return a WorkflowBuilder (fluent, unbuilt)
        or a ready WorkflowGraph — both are handled.
        """
        spec = self.get(workflow_id)
        if spec.builder is None:
            raise ValueError(
                f"workflow {workflow_id!r} is agent-guided and runs through the agent harness"
            )
        result = spec.builder()
        if hasattr(result, "build") and callable(result.build):
            return result.build()
        return result

    # ---- introspection -------------------------------------------------------
    def describe(self) -> str:
        """Human/LLM-readable catalog: id, name, triggers, prompts, priority."""
        lines = []
        for s in self.list():
            lines.append(
                f"- {s.workflow_id} ({s.name}) pri={s.priority} "
                f"mode={s.execution_mode} triggers={s.triggers} "
                f"prompts={s.prompt_refs} :: {s.description}"
            )
        return "\n".join(lines) if lines else "(no workflows registered)"
