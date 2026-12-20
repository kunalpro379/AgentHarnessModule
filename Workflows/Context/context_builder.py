"""WorkflowContextBuilder — turns the registry into agent context.

Combines `WorkflowRegistry` (what exists, when it triggers) with
`PromptRegistry` (which prompts each workflow uses) into a single
context block. This is what tells an agent *kab kya kaise run hoga*:

    ctx = builder.build(agent_intent="order_status")
    # -> {"catalog": ..., "matched": [...], "prompts": {...}, "run_order": [...]}
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from Workflows.Registry.workflow_registry import WorkflowRegistry, WorkflowSpec

if TYPE_CHECKING:
    from Agents.Prompts.registry import PromptRegistry


class WorkflowContextBuilder:
    """Builds the workflow-aware context slice for an agent run."""

    def __init__(
        self,
        workflows: WorkflowRegistry,
        prompts: "PromptRegistry | None" = None,
    ) -> None:
        self.workflows = workflows
        self.prompts = prompts

    # ---- context assembly ----------------------------------------------------
    def build(self, agent_intent: str | None = None) -> dict[str, Any]:
        """Return structured context: catalog + intent-matched run plan."""
        matched = self.workflows.match(agent_intent) if agent_intent else []
        return {
            "catalog": self.workflows.describe(),
            "matched": [s.workflow_id for s in matched],
            "prompts": self._resolve_prompts(matched or self.workflows.list()),
            "run_order": [s.workflow_id for s in (matched or self.workflows.list())],
        }

    def render(self, agent_intent: str | None = None) -> str:
        """Prompt-ready text block describing available workflows + triggers."""
        ctx = self.build(agent_intent)
        lines = ["Available workflows:", ctx["catalog"]]
        if agent_intent:
            lines.append(f"\nIntent '{agent_intent}' matches: {ctx['matched'] or 'none'}")
        if ctx["prompts"]:
            lines.append("\nPrompt bindings:")
            lines += [f"- {k}: {v}" for k, v in ctx["prompts"].items()]
        return "\n".join(lines)

    # ---- internals -------------------------------------------------------------
    def _resolve_prompts(self, specs: list[WorkflowSpec]) -> dict[str, str]:
        """workflow_id -> rendered prompt ref(s). Uses PromptRegistry when wired."""
        out: dict[str, str] = {}
        for s in specs:
            if self.prompts is not None:
                rendered = [self.prompts.get(r) for r in s.prompt_refs]
                out[s.workflow_id] = ", ".join(str(r) for r in rendered)
            else:
                out[s.workflow_id] = ", ".join(s.prompt_refs) or "(none)"
        return out
