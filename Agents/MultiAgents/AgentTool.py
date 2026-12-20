from __future__ import annotations

import copy
import threading
from typing import TYPE_CHECKING, Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.Tools.Registry import ToolRegistry


class AgentAsTool:
    def __init__(
        self,
        agent: "Harness",
        *,
        name: str,
        description: str = "",
        preserve_context: bool = False,
        delegate: bool = False,
    ) -> None:
        self.agent = agent
        self.name = name
        self.description = description or f"Delegate a subtask to the {name} agent."
        self.preserve_context = preserve_context
        self.delegate = delegate
        self._lock = threading.Lock()
        self._initial_history = copy.deepcopy(agent.history)
        self._initial_extra = copy.deepcopy(agent.state.extra)
        self._initial_call_count = agent._call_count
        self._initial_call_seq = agent._call_seq

    def reset_state(self) -> None:
        self.agent.history = copy.deepcopy(self._initial_history)
        self.agent.state.extra = copy.deepcopy(self._initial_extra)
        self.agent.state.plan = None
        self.agent._call_count = self._initial_call_count
        self.agent._call_seq = self._initial_call_seq

    def invoke(self, task: str) -> ToolOutput:
        if not task or not str(task).strip():
            return ToolOutput("task must not be empty", is_error=True)
        if not self._lock.acquire(blocking=False):
            return ToolOutput(f"Agent '{self.name}' is already processing a request", is_error=True)
        try:
            if not self.preserve_context:
                self.reset_state()
            self.agent._emit(
                "subagent_event",
                {
                    "id": f"tool_{self.name}_{id(self)}",
                    "title": f"{self.name}: {str(task)[:60]}",
                    "role": self.name,
                    "prompt": str(task)[:200],
                    "status": "in_progress",
                },
            )
            result = self.agent.run(str(task))
            text = (result.text or "").strip() or "(no output)"
            self.agent._emit(
                "subagent_event",
                {
                    "id": f"tool_{self.name}_{id(self)}",
                    "title": f"{self.name}: {str(task)[:60]}",
                    "role": self.name,
                    "status": "done" if result.status in ("done", "completed") else "failed",
                    "result": text[:500],
                },
            )
            return ToolOutput(
                text,
                is_error=result.status not in ("done", "completed"),
                data={"status": result.status, "steps": result.steps, "delegate": self.delegate},
            )
        except Exception as error:
            return ToolOutput(f"Agent '{self.name}' error: {error}", is_error=True)
        finally:
            self._lock.release()

    def register_into(self, registry: "ToolRegistry", risk: Risk = Risk.WORKSPACE_WRITE) -> None:
        adapter = self

        def call_agent(input: str) -> ToolOutput:
            return adapter.invoke(input)

        call_agent.__name__ = self.name
        call_agent.__doc__ = f"{self.description}\n\nArgs:\n    input: The input prompt or subtask to send to {self.name}."
        registry.register(call_agent, name=self.name, risk=risk)
