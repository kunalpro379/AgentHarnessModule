"""AutomationBuilder facade: NL/spec -> persisted WorkflowSpec -> run."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from Agents.Agents.AgentBuilder.builder import AgentBuilder
from Agents.Agents.AgentBuilder.store import list_all as list_agents
from Agents.Agents.AutomationBuilder import planner, store
from Agents.Agents.AutomationBuilder.runner import (
    AutomationResult, AutomationRunner)
from Agents.Agents.AutomationBuilder.workflow_spec import WorkflowSpec

if TYPE_CHECKING:
    from Agents.LLM.Model import ModelProvider


class AutomationBuilder:
    def __init__(self, workspace: str | Path,
                 model: "ModelProvider | None" = None,
                 model_name: str | None = None,
                 console=None) -> None:
        self.workspace = Path(workspace).resolve()
        self.console = console
        self.agent_builder = AgentBuilder(
            self.workspace, model=model, model_name=model_name,
            console=console)
        self.runner = AutomationRunner(
            self.workspace, model=model, model_name=model_name,
            console=console, agent_builder=self.agent_builder)

    @property
    def model(self) -> "ModelProvider":
        return self.agent_builder.model

    # ---------------------------------------------------------- create

    def create_from_description(self, description: str) -> WorkflowSpec:
        known = list(list_agents(self.workspace).keys())
        data = planner.plan_workflow_safe(
            description, self.model, known_agents=known)
        return self.create_from_spec(data)

    def create_from_spec(self, spec: dict[str, Any] | WorkflowSpec
                         ) -> WorkflowSpec:
        ws = (spec if isinstance(spec, WorkflowSpec)
              else WorkflowSpec.from_dict(spec))
        store.save(ws, self.workspace)
        return ws

    # ---------------------------------------------------------- run

    def run(self, spec_or_name, input_text: str = "",
            event_emitter=None) -> AutomationResult:
        if event_emitter is not None:
            self.runner._event_emitter = event_emitter
        return self.runner.run(spec_or_name, input_text)

    # ---------------------------------------------------------- query

    def list(self) -> dict[str, WorkflowSpec]:
        return store.list_all(self.workspace)
