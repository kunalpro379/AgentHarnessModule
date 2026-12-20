from __future__ import annotations

import asyncio
import time
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from Agents.Agents.AgentConfig import AgentConfig
from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

from .Base import MultiAgentBase
from ._types import MultiAgentResult, NodeResult, Status, now


@dataclass
class SubAgentTask:
    id: str
    title: str
    role: str
    prompt: str
    status: str = "pending"
    result: Optional[str] = None
    started_at: Optional[float] = None
    completed_at: Optional[float] = None


class DeepAgentOrchestrator(MultiAgentBase):
    def __init__(
        self,
        parent_agent: Any,
        event_emitter: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
        id: str = "deep_agents",
    ) -> None:
        self.id = id
        self.parent = parent_agent
        self.event_emitter = event_emitter
        self.active_tasks: List[SubAgentTask] = []
        self.current_focus: str = ""
        self.start_time: float = time.time()

    def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        if self.event_emitter:
            try:
                res = self.event_emitter(event_type, payload)
                if asyncio.iscoroutine(res):
                    asyncio.create_task(res)
            except Exception:
                pass
            return
        if self.parent is not None and hasattr(self.parent, "_emit"):
            try:
                self.parent._emit(event_type, payload)
            except Exception:
                pass

    def _emit_checklist(self, focus: Optional[str] = None) -> None:
        if focus:
            self.current_focus = focus
        elapsed_sec = int(time.time() - self.start_time)
        mins = elapsed_sec // 60
        secs = elapsed_sec % 60
        elapsed_str = f"{mins}m {secs:02d}s"
        nodes = [
            {
                "id": t.id,
                "node_id": t.id,
                "name": t.role,
                "title": t.title,
                "status": (
                    "completed"
                    if t.status in ("done", "completed")
                    else ("executing" if t.status == "in_progress" else t.status)
                ),
            }
            for t in self.active_tasks
        ]
        payload = {
            "orchestrator": "deep_agents",
            "kind": "plan",
            "nodes": nodes,
            "focus": self.current_focus,
            "elapsed": elapsed_str,
            "total": len(self.active_tasks),
            "completed": sum(1 for t in self.active_tasks if t.status == "done"),
        }
        self._emit("multiagent_event", payload)

    def _child_emitter(self, task: SubAgentTask) -> Callable[[str, Dict[str, Any]], None]:
        def _emit_child(event_type: str, data: Dict[str, Any]) -> None:
            if event_type in ("task_start", "sandbox_status", "checklist_update", "final", "done"):
                return
            enriched = dict(data) if isinstance(data, dict) else {"value": data}
            enriched["is_subagent"] = True
            enriched.setdefault("subagent_id", task.id)
            enriched.setdefault("subagent_role", task.role)
            self._emit(event_type, enriched)
            if event_type == "command_exec":
                cmd = str(enriched.get("command") or "").strip().splitlines()[0][:80]
                elapsed_sec = max(0, int(time.time() - (task.started_at or time.time())))
                if cmd:
                    self._emit(
                        "subagent_event",
                        {
                            "id": task.id,
                            "title": task.title,
                            "role": task.role,
                            "orchestrator": "deep_agents",
                            "status": "in_progress",
                            "detail": cmd,
                            "background": True,
                            "elapsed": f"{elapsed_sec}s",
                        },
                    )

        return _emit_child

    def run_subagent_worker(self, task: SubAgentTask) -> SubAgentTask:
        task.status = "in_progress"
        task.started_at = time.time()
        self._emit_checklist(focus=f"DeepAgent '{task.role}': {task.title}")
        self._emit(
            "multiagent_event",
            {
                "orchestrator": "deep_agents",
                "kind": "node_start",
                "node_id": task.id,
                "name": f"{task.role}: {task.title}",
                "status": "executing",
                "detail": task.prompt[:200],
            },
        )
        self._emit(
            "subagent_event",
            {
                "id": task.id,
                "title": task.title,
                "role": task.role,
                "prompt": task.prompt,
                "orchestrator": "deep_agents",
                "background": True,
                "status": "in_progress",
                "elapsed": "0s",
            },
        )
        try:
            from Agents.Agents.Harness import Harness
            from Agents.Tools.Toolset import coding_tools

            sub_config = AgentConfig(
                max_steps=12,
                sandbox=self.parent.config.sandbox,
                preset="minimal",
                context_budget=min(int(getattr(self.parent.config, "context_budget", 12000)), 12000),
                allow_delegate=False,
                background_tasks=False,
                is_subagent=True,
                subagent_id=task.id,
                subagent_role=task.role,
            )
            sub_config.event_emitter = self._child_emitter(task)
            sub_tools = coding_tools("minimal")
            sub_harness = Harness(
                model=self.parent.model,
                workspace=self.parent.workspace,
                config=sub_config,
                tools=sub_tools,
                sandbox=self.parent.sandbox,
                policy=self.parent.policy,
                log=self.parent.log,
            )
            from Agents.LLM.Model import current_model_stream_callback, model_stream_callback

            stream_callback = current_model_stream_callback()
            if stream_callback is None:
                res = sub_harness.run(f"[{task.role}] {task.prompt}")
            else:
                with model_stream_callback(stream_callback, source=task.role):
                    res = sub_harness.run(f"[{task.role}] {task.prompt}")
            task.result = res.text if res and hasattr(res, "text") else ""
            task.status = "done" if res and res.status in ("done", "completed") else "failed"
        except Exception as e:
            task.result = f"Error: {e}"
            task.status = "failed"
        finally:
            task.completed_at = time.time()
            elapsed_sec = max(0, int(task.completed_at - (task.started_at or task.completed_at)))
            self._emit_checklist()
            self._emit(
                "multiagent_event",
                {
                    "orchestrator": "deep_agents",
                    "kind": "node_stop",
                    "node_id": task.id,
                    "name": f"{task.role}: {task.title}",
                    "status": "completed" if task.status == "done" else "failed",
                    "result_preview": (task.result or "")[:300],
                    "execution_time": elapsed_sec,
                },
            )
            self._emit(
                "subagent_event",
                {
                    "id": task.id,
                    "title": task.title,
                    "role": task.role,
                    "prompt": task.prompt,
                    "orchestrator": "deep_agents",
                    "background": True,
                    "status": task.status,
                    "result": (task.result or "")[:600],
                    "elapsed": f"{elapsed_sec}s",
                },
            )
        return task

    def run_parallel(self, tasks_data: List[Dict[str, str]], max_workers: int = 3) -> List[SubAgentTask]:
        self.start_time = time.time()
        self.active_tasks = [
            SubAgentTask(
                id=f"agent_{i+1}",
                title=t.get("title") or t.get("task") or f"Task {i+1}",
                role=t.get("role") or "Specialist Agent",
                prompt=t.get("prompt") or t.get("task") or "",
                status="pending",
            )
            for i, t in enumerate(tasks_data)
        ]
        self._emit_checklist(focus=f"Spawning {len(self.active_tasks)} asynchronous subagents...")
        with ThreadPoolExecutor(max_workers=min(len(self.active_tasks), max_workers)) as executor:
            futures = {
                executor.submit(
                    copy_context().run, self.run_subagent_worker, task
                ): task
                for task in self.active_tasks
            }
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception:
                    pass
        self._emit_checklist(focus="All asynchronous subagents completed.")
        return self.active_tasks

    def run(self, task: str, invocation_state: dict[str, Any] | None = None) -> MultiAgentResult:
        specs = (invocation_state or {}).get("tasks") or [{"title": task[:60], "role": "Specialist", "prompt": task}]
        t0 = now()
        outcomes = self.run_parallel(specs)
        results = {
            t.id: NodeResult(
                result=t.result or "",
                execution_time=(t.completed_at or now()) - (t.started_at or t0),
                status=Status.COMPLETED if t.status == "done" else Status.FAILED,
            )
            for t in outcomes
        }
        overall = Status.FAILED if any(r.status == Status.FAILED for r in results.values()) else Status.COMPLETED
        return MultiAgentResult(
            status=overall,
            results=results,
            execution_time=now() - t0,
            node_history=[t.id for t in outcomes],
            orchestrator="deep_agents",
            execution_count=len(outcomes),
        )


def register_deep_agent_tools(
    tool_registry: Any,
    parent_agent: Any,
    event_emitter: Optional[Callable[..., Any]] = None,
) -> None:
    orchestrator = DeepAgentOrchestrator(parent_agent, event_emitter)

    def run_deep_agents(tasks: list[dict], focus: str = "") -> ToolOutput:
        """Run multiple specialized subagents concurrently in parallel and stream their real-time checklist.

        Args:
            tasks: List of objects with keys {"title": str, "role": str, "prompt": str}
            focus: Description of the high-level objective
        """
        if not tasks:
            return ToolOutput("No subagent tasks provided.", is_error=True)
        if focus:
            orchestrator._emit_checklist(focus=focus)
        results = orchestrator.run_parallel(tasks)
        summary_lines = [f"### Deep Agents Parallel Run Results ({len(results)} tasks completed):"]
        for t in results:
            summary_lines.append(f"- **{t.title}** ({t.role}): {t.status} - {t.result[:120] if t.result else 'OK'}")
        return ToolOutput("\n".join(summary_lines))

    def update_checklist(steps: list[dict], focus: str = "") -> ToolOutput:
        """Updates the live checklist UI card shown to the user.

        Args:
            steps: List of objects with {"title": str, "status": "pending"|"in_progress"|"done"|"failed"}
            focus: Current active focus string
        """
        orchestrator.active_tasks = [
            SubAgentTask(
                id=f"step_{i+1}",
                title=s.get("title", f"Step {i+1}"),
                role=s.get("role", "Task"),
                prompt="",
                status=s.get("status", "pending"),
            )
            for i, s in enumerate(steps)
        ]
        orchestrator._emit_checklist(focus=focus)
        return ToolOutput(f"Updated checklist with {len(steps)} steps.")

    tool_registry.register(run_deep_agents, name="run_deep_agents", risk=Risk.WORKSPACE_WRITE)
    tool_registry.register(update_checklist, name="update_checklist", risk=Risk.READ)
