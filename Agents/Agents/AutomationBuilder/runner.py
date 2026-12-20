"""AutomationRunner: WorkflowSpec/name -> Graph execution -> AutomationResult."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from Agents.Agents.AgentBuilder.builder import AgentBuilder
from Agents.Agents.AutomationBuilder import store
from Agents.Agents.AutomationBuilder.executor import compile_graph
from Agents.Agents.AutomationBuilder.workflow_spec import WorkflowSpec
from Agents.MultiAgents._types import Status

if TYPE_CHECKING:
    from Agents.LLM.Model import ModelProvider


@dataclass
class AutomationResult:
    status: str = "failed"
    output: str = ""
    node_results: dict[str, str] = field(default_factory=dict)
    node_statuses: dict[str, str] = field(default_factory=dict)
    elapsed_s: float = 0.0
    error: str = ""


def _result_text(node_result) -> str:
    try:
        return str(node_result.text() or "")
    except Exception:
        return str(getattr(node_result, "result", "") or "")


class AutomationRunner:
    def __init__(self, workspace: str | Path,
                 model: "ModelProvider | None" = None,
                 model_name: str | None = None,
                 console=None,
                 agent_builder: AgentBuilder | None = None,
                 event_emitter=None) -> None:
        self.workspace = Path(workspace).resolve()
        self._model = model
        self._model_name = model_name
        self.console = console
        self._event_emitter = event_emitter
        self.agent_builder = agent_builder or AgentBuilder(
            self.workspace, model=model, model_name=model_name,
            console=console)

    @property
    def model(self) -> "ModelProvider":
        return self.agent_builder.model

    # ---------------------------------------------------------- spec

    def _resolve_spec(self, spec_or_name) -> tuple[WorkflowSpec, str]:
        if isinstance(spec_or_name, WorkflowSpec):
            return spec_or_name, spec_or_name.name
        if isinstance(spec_or_name, dict):
            spec = WorkflowSpec.from_dict(spec_or_name)
            return spec, spec.name
        name = str(spec_or_name)
        return store.load(name, self.workspace), name

    # ---------------------------------------------------------- run

    def run(self, spec_or_name, input_text: str = "") -> AutomationResult:
        spec, name = self._resolve_spec(spec_or_name)
        task = (input_text or "").strip() or (spec.input or "").strip() \
            or spec.description or spec.name
        started = time.time()
        result = AutomationResult()
        try:
            graph = compile_graph(
                spec, workspace=self.workspace, model=self.model,
                agent_builder=self.agent_builder).build(
                    event_emitter=self._event_emitter)
            graph_result = graph.run(task)
            state = graph.state
            result.node_results = {
                nid: _result_text(r) for nid, r in state.results.items()}
            result.node_statuses = {
                nid: (r.status.value if hasattr(r.status, "value")
                      else str(r.status))
                for nid, r in state.results.items()}
            out_id = spec.output or spec.sink_node()
            result.output = result.node_results.get(out_id, "")
            failed = [n for n, s in result.node_statuses.items()
                      if s == Status.FAILED.value]
            result.status = ("done" if graph_result.status == Status.COMPLETED
                             and out_id not in failed else "failed")
            if failed:
                result.error = f"failed nodes: {', '.join(failed)}"
        except Exception as exc:
            result.status = "failed"
            result.error = str(exc)
        result.elapsed_s = round(time.time() - started, 2)
        try:
            store.touch_state(
                name, self.workspace,
                last_run=datetime.now(timezone.utc).isoformat(),
                last_status=result.status,
                last_error=result.error or "",
            )
        except Exception:
            pass
        return result
