"""Background task policy, routing, execution, and result delivery for one Harness."""

from __future__ import annotations

import copy
import dataclasses
import json
import logging
import math
import time
from typing import TYPE_CHECKING, Any, Literal

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput
from Agents.Tools.Registry import format_call_errors
from Agents.Types.Messages import ToolCall

from ._engine import TaskEngine
from ._types import BackgroundTaskRecord, TaskOutcome, is_terminal

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.Tools.Registry import ToolRegistry

logger = logging.getLogger(__name__)

BACKGROUND_ARG = "_background_execution"
DEFAULT_MANAGE_TOOL_NAME = "manage_background_task"
BACKGROUND_AGENT_TOOL_NAME = "background_agent"
BACKGROUND_AGENTS_TOOL_NAME = "background_agents"
_SUBAGENT_RESULT_CAP = 8000

# Tools that must always run on the agent loop thread.
_FOREGROUND_ONLY = {"update_plan"}


class BackgroundTaskManager:
    """Route tool calls to background workers and deliver their results.

    A task is either a ``tool`` execution (the same validate → permission →
    execute pipeline the foreground loop uses) or a ``subagent`` run (a
    delegated child Harness). Results are collected by the agent loop and
    injected as synthetic ``manage_background_task`` tool-call pairs.
    """

    def __init__(
        self,
        harness: "Harness",
        *,
        engine: TaskEngine | None = None,
        manage_tool_name: str = DEFAULT_MANAGE_TOOL_NAME,
        agentic: bool = True,
        always: tuple[str, ...] | list[str] = (),
        never: tuple[str, ...] | list[str] = (),
        max_concurrency: int = 4,
        timeout: float = math.inf,
        depth: int = 0,
        max_depth: int = 3,
        agent_max_steps: int = 40,
        owner: str | None = None,
    ) -> None:
        """Initialize the manager.

        Args:
            harness: Owning agent loop. Workers call back into its tools,
                policy, tracer, and event log.
            engine: Shared task engine. Pass one to let tasks survive across
                Harness instances (e.g. per-message webserver runs).
            manage_tool_name: Name of the list/get/cancel tool registered on
                the agent. Keep stable across sessions.
            agentic: When True, eligible tools accept a
                ``_background_execution`` boolean argument so the model can
                choose per call.
            always: Tool names that always run in the background.
            never: Tool names that never run in the background.
            max_concurrency: Worker pool size when creating a new engine.
            timeout: Per-execution timeout in seconds when creating a new
                engine. Ignated when ``engine`` is supplied.
            depth: Nesting level of this manager. Root agents are 0;
                subagents spawned via ``background_agent`` are depth + 1.
            max_depth: Deepest nesting level allowed to spawn further
                background agents. Guards against unbounded agent trees.
            agent_max_steps: Default step budget for background subagents.
            owner: Ownership token scoping which tasks this manager waits
                for and delivers. Root managers default to a stable
                per-engine token so rebuilt Harness instances adopt prior
                tasks; subagent managers get a unique nested token.
        """
        self._harness = harness
        self.manage_tool_name = manage_tool_name
        self._agentic = agentic
        self._always = set(always)
        self._never = set(never) | _FOREGROUND_ONLY | {
            manage_tool_name, BACKGROUND_AGENT_TOOL_NAME, BACKGROUND_AGENTS_TOOL_NAME}
        self._depth = depth
        self._max_depth = max_depth
        self._agent_max_steps = agent_max_steps
        self._engine = engine or TaskEngine(
            max_concurrency=max_concurrency,
            timeout=timeout,
            on_task_updated=self._emit_engine_update,
        )
        self._owner = owner or f"root:{id(self._engine)}"
        self._reserved = {manage_tool_name, BACKGROUND_AGENT_TOOL_NAME,
                          BACKGROUND_AGENTS_TOOL_NAME}

    # ------------------------------------------------------------ lifecycle

    @property
    def engine(self) -> TaskEngine:
        return self._engine

    @property
    def depth(self) -> int:
        return self._depth

    @property
    def max_depth(self) -> int:
        return self._max_depth

    @property
    def agent_max_steps(self) -> int:
        return self._agent_max_steps

    @property
    def owner(self) -> str:
        return self._owner

    def register_tools(self, registry: "ToolRegistry") -> None:
        """Register the manage and background_agent tools on the agent."""
        registry.register(self._manage_background_task, name=self.manage_tool_name, risk=Risk.READ)
        registry.register(self._background_agent, name=BACKGROUND_AGENT_TOOL_NAME, risk=Risk.WORKSPACE_WRITE)
        registry.register(self._background_agents, name=BACKGROUND_AGENTS_TOOL_NAME, risk=Risk.WORKSPACE_WRITE)

    # -------------------------------------------------------------- routing

    def _eligible(self, name: str) -> bool:
        return (
            name in self._harness.tools
            and name not in self._never
            and name not in self._reserved
        )

    def route(self, call: ToolCall, step: int) -> ToolOutput | None:
        """Decide foreground vs background execution for one tool call.

        Strips ``_background_execution`` from ``call.arguments`` so the tool
        never sees the selection flag.

        Returns:
            An acknowledgement ``ToolOutput`` when the call was dispatched to
            a background task, an error ``ToolOutput`` when the flag is
            malformed, or ``None`` to run the call in the foreground.
        """
        args = call.arguments
        flag = None
        if isinstance(args, dict) and BACKGROUND_ARG in args:
            flag = args.pop(BACKGROUND_ARG)
            if not isinstance(flag, bool):
                return ToolOutput(f"'{BACKGROUND_ARG}' must be a boolean", is_error=True)
        name = call.name
        if not self._eligible(name):
            return None
        if name in self._always or (self._agentic and flag is True):
            record = self._engine.submit(
                kind="tool",
                name=name,
                payload={
                    "arguments": copy.deepcopy(args or {}),
                    "tool_call_id": call.id,
                    "step": step,
                    "owner": self._owner,
                },
                execute=self._execute_tool,
                step=step,
            )
            self._emit_task_event(record)
            return ToolOutput(
                self._ack_text(record),
                kind="background_ack",
                data={
                    "task_id": record.task_id,
                    "kind": record.kind,
                    "name": record.name,
                    "status": record.status,
                    "background": True,
                },
            )
        return None

    def _ack_text(self, record: BackgroundTaskRecord) -> str:
        return "\n".join(
            [
                "Background task dispatched.",
                "",
                f"Task ID: {record.task_id}",
                f"Kind: {record.kind}",
                f"Name: {record.name}",
                f"Status: {record.status}",
                "",
                "The task is running in the background. Continue without waiting or polling.",
                "The final result will be delivered automatically when the task completes.",
            ]
        )

    # ------------------------------------------------------------ execution

    def _execute_tool(self, record: BackgroundTaskRecord) -> TaskOutcome:
        """Run one tool call through the standard pipeline on a worker thread."""
        harness = self._harness
        payload = record.payload
        call = ToolCall(
            name=record.name,
            arguments=payload.get("arguments") or {},
            id=str(payload.get("tool_call_id") or record.task_id),
        )
        step = int(payload.get("step") or 0)
        ctx = dataclasses.replace(harness.ctx, cancel_signal=record.cancel_signal)

        harness.log.append("ToolCall", step, id=call.id, name=call.name, arguments=call.arguments)
        errors = harness.tools.validate(call)
        if errors:
            out = ToolOutput(format_call_errors(call, errors), is_error=True)
        else:
            risk = harness.tools[call.name].risk_for(call.arguments)
            decision = harness.policy.check(call.name, call.arguments, risk)
            if risk > Risk.READ or not decision.allowed:
                harness.log.append(
                    "Approval", step, id=call.id, name=call.name,
                    risk=risk.name, allowed=decision.allowed,
                    asked=decision.asked, reason=decision.reason,
                )
            if not decision.allowed:
                out = ToolOutput(
                    f"Permission denied for {call.name} ({risk.name}): {decision.reason}. "
                    "Choose a different approach.",
                    is_error=True,
                )
            else:
                with harness.tracer.span("tool", call.name, step) as span:
                    out = harness.tools.execute(call, ctx)
                    span.ok = not out.is_error
                if isinstance(out, ToolOutput):
                    out.content = harness._truncate_observation(out.content)

        content = out.content if isinstance(out, ToolOutput) else str(out)
        is_error = out.is_error if isinstance(out, ToolOutput) else False
        harness.log.append("ToolResult", step, id=call.id, name=call.name,
                           content=content, is_error=is_error)
        harness._emit("command_exec", {
            "command": f"{call.name} (background)",
            "tool": call.name,
            "call_id": call.id,
            "cwd": f"...\\{harness.workspace.name}",
            "output": content[:3000],
            "status": "Error" if is_error else "Done",
            "sandbox": getattr(harness.sandbox, "name", "local"),
            "background": True,
            "task_id": record.task_id,
        })
        if is_error:
            return TaskOutcome(
                status="failed",
                result=content,
                error={"type": "tool_error", "message": content[:500]},
            )
        return TaskOutcome(status="completed", result=content)

    def _execute_subagent(self, record: BackgroundTaskRecord) -> TaskOutcome:
        """Run a delegated child agent on a worker thread."""
        from Agents.MultiAgents.Delegate import DelegateAgent, _resolve_subagent_profile

        harness = self._harness
        task_text = str(record.payload.get("task") or "")
        raw_role = str(record.payload.get("role") or "Specialist")
        raw_skills = record.payload.get("skills") or ""
        allow_edit = bool(record.payload.get("allow_edit", False))
        role, _, resolved_skills = _resolve_subagent_profile(
            getattr(harness, "workspace", None), raw_role, raw_skills
        )
        title = str(record.payload.get("title") or task_text.splitlines()[0][:64] or role)
        raw_max_steps = int(record.payload.get("max_steps") or 0)
        max_steps = raw_max_steps if raw_max_steps > 0 else self._agent_max_steps
        depth = int(record.payload.get("depth") or 0) + 1
        started = time.time()
        harness._emit("subagent_event", {
            "id": record.task_id, "title": title, "role": role,
            "skills": resolved_skills, "prompt": task_text[:300],
            "status": "in_progress", "background": True, "depth": depth, "elapsed": "0s",
        })
        try:
            result = DelegateAgent(
                harness, max_steps=max_steps, role=role,
                skills=resolved_skills,
                allow_edit=allow_edit,
                subagent_id=record.task_id,
                background_engine=self._engine,
                background_depth=depth,
                background_max_depth=self._max_depth,
                background_agent_max_steps=self._agent_max_steps,
                background_owner=f"{self._owner}/sub/{record.task_id}",
            ).run(task_text)
        except Exception as error:
            elapsed = max(0, int(time.time() - started))
            harness._emit("subagent_event", {
                "id": record.task_id, "title": title, "role": role,
                "skills": resolved_skills, "prompt": task_text[:300],
                "status": "failed", "result": f"Error: {error}", "background": True,
                "depth": depth, "elapsed": f"{elapsed}s",
            })
            return TaskOutcome(
                status="failed",
                result=f"Error: {error}",
                error={"type": "execution_error", "message": str(error) or "subagent failed"},
            )
        elapsed = max(0, int(time.time() - started))
        text = (result.text or "").strip() or "(no summary)"
        if len(text) > _SUBAGENT_RESULT_CAP:
            text = text[:_SUBAGENT_RESULT_CAP] + "\n[... truncated]"
        header = f"[background subagent {result.status} after {result.steps} steps]"
        body = f"{header}\n{text}"
        ui_status = "done" if result.status in ("done", "completed") else "failed"
        harness._emit("subagent_event", {
            "id": record.task_id, "title": title, "role": role,
            "skills": resolved_skills, "prompt": task_text[:300],
            "status": ui_status, "result": text[:500], "background": True,
            "depth": depth, "elapsed": f"{elapsed}s",
        })
        if result.status in ("done", "completed"):
            return TaskOutcome(status="completed", result=body)
        return TaskOutcome(
            status="failed",
            result=body,
            error={"type": "execution_error",
                   "message": f"subagent ended with status '{result.status}'"},
        )

    # --------------------------------------------------------- manage tool

    def _manage_background_task(
        self, mode: Literal["list", "get", "cancel"], task_id: str = ""
    ) -> ToolOutput:
        """List, inspect, or cancel background tasks.

        Results are delivered automatically as synthetic tool calls; do not
        poll for results.

        Args:
            mode: Whether to list, inspect, or cancel background tasks.
            task_id: The background task ID returned at dispatch. Required for get and cancel.
        """
        if mode == "list":
            listing = [
                {
                    "task_id": r.task_id,
                    "kind": r.kind,
                    "name": r.name,
                    "status": r.status,
                    "created_at": r.created_at,
                }
                for r in self._engine.list()
            ]
            return ToolOutput(json.dumps({"tasks": listing}, indent=2))
        if not task_id:
            return ToolOutput(f"task_id is required for mode '{mode}'", is_error=True)
        record = self._engine.get(task_id)
        if record is None:
            known = [r.task_id for r in self._engine.list()][:20]
            return ToolOutput(
                f"Background task '{task_id}' was not found among this agent's tasks ({', '.join(known) or 'none'}). "
                "Jobs queued by run_credit_cases_async are credit jobs, not agent tasks: their progress is shown "
                "in the Tasks panel and their results can be read with query_credit_db. Do not poll this tool.",
                is_error=True,
            )
        if mode == "get":
            payload = {
                "task_id": record.task_id,
                "kind": record.kind,
                "name": record.name,
                "status": record.status,
                "created_at": record.created_at,
                "last_updated_at": record.last_updated_at,
                "delivered": record.delivered,
            }
            if record.result is not None:
                payload["result"] = record.result
            if record.error is not None:
                payload["error"] = record.error
            return ToolOutput(json.dumps(payload, indent=2, default=str))
        updated = self._engine.cancel(task_id, reason="Cancellation requested")
        return ToolOutput(json.dumps({
            "task_id": updated.task_id, "status": updated.status,
        }, indent=2))

    def _can_spawn_agent(self) -> bool:
        return self._depth < self._max_depth

    def _submit_subagent(
        self,
        task: str,
        role: str,
        max_steps: int,
        skills: str = "",
        allow_edit: bool = False,
    ) -> BackgroundTaskRecord | ToolOutput:
        if not self._can_spawn_agent():
            return ToolOutput(
                f"background spawn depth limit reached ({self._max_depth}); "
                "this agent cannot spawn further background agents", is_error=True)
        record = self._engine.submit(
            kind="subagent",
            name=role or "Specialist",
            payload={
                "task": task,
                "role": role or "Specialist",
                "skills": skills,
                "allow_edit": bool(allow_edit),
                "max_steps": max_steps,
                "depth": self._depth,
                "owner": self._owner,
            },
            execute=self._execute_subagent,
        )
        self._emit_task_event(record)
        return record

    def _background_agent(
        self,
        task: str,
        role: str = "Specialist",
        skills: str = "",
        allow_edit: bool = False,
        max_steps: int = 0,
    ) -> ToolOutput:
        """Run a self-contained subtask in a background subagent.

        The subagent gets a fresh child agent with codebase search, web_search/fetch_url
        online research, skill discovery/loading (load_skill/find_skills/install_skill),
        and optional file editing tools, and returns a summary. Use for research,
        exploration, or parallel work you do not need to wait for.

        Args:
            task: The subtask, e.g. "find every usage of rate limiting in src/".
            role: Specialist role name or roster key from `.agents/subagents/roster.json`.
            skills: Optional comma-separated skill or tool names for this subagent.
            allow_edit: Set True if the subagent needs write/edit access to workspace files.
            max_steps: Step budget for the subagent (0 = default).
        """
        if not task.strip():
            return ToolOutput("task must not be empty", is_error=True)
        result = self._submit_subagent(task, role, max_steps, skills=skills, allow_edit=allow_edit)
        if isinstance(result, ToolOutput):
            return result
        return ToolOutput(self._ack_text(result))

    def _background_agents(self, tasks: list) -> ToolOutput:
        """Spawn multiple background subagents in one call.

        Each entry may be a task string or an object with ``task``,
        optional ``role``, optional ``skills``, optional ``allow_edit``,
        and optional ``max_steps``. All agents run in parallel on the shared
        worker pool; results are delivered automatically as they finish.

        Args:
            tasks: List of subtasks to run as background subagents.
        """
        if not isinstance(tasks, list) or not tasks:
            return ToolOutput("tasks must be a non-empty list", is_error=True)
        records: list[BackgroundTaskRecord] = []
        errors: list[str] = []
        for i, item in enumerate(tasks):
            if isinstance(item, str):
                spec = {"task": item}
            elif isinstance(item, dict):
                spec = item
            else:
                errors.append(f"tasks[{i}]: expected string or object")
                continue
            task_text = str(spec.get("task") or "").strip()
            if not task_text:
                errors.append(f"tasks[{i}]: missing 'task'")
                continue
            try:
                ms = int(spec.get("max_steps") or 0)
            except (TypeError, ValueError):
                ms = 0
            result = self._submit_subagent(
                task_text,
                str(spec.get("role") or "Specialist"),
                ms,
                skills=str(spec.get("skills") or ""),
                allow_edit=bool(spec.get("allow_edit", False)),
            )
            if isinstance(result, ToolOutput):
                errors.append(f"tasks[{i}]: {result.content.splitlines()[0]}")
            else:
                records.append(result)
        lines = [f"Dispatched {len(records)} background subagent(s):"]
        for r in records:
            lines += ["", f"- Task ID: {r.task_id}", f"  Name: {r.name}"]
        if errors:
            lines += ["", "Skipped:"] + [f"- {e}" for e in errors]
        lines += ["", "Results will be delivered automatically as tasks finish."]
        return ToolOutput("\n".join(lines))

    # ------------------------------------------------------------ delivery

    def _own(self, record: BackgroundTaskRecord) -> bool:
        """Return whether this manager owns (submitted) the record."""
        owner = (record.payload or {}).get("owner")
        return owner is None or owner == self._owner

    def _own_records(self) -> list[BackgroundTaskRecord]:
        return [r for r in self._engine.list() if self._own(r)]

    def collect_deliveries(self) -> list[tuple[BackgroundTaskRecord, str]]:
        """Return finished, not-yet-delivered tasks and mark them delivered."""
        delivered: list[tuple[BackgroundTaskRecord, str]] = []
        for record in self._own_records():
            if not is_terminal(record.status) or record.delivered:
                continue
            self._engine.mark_delivered(record.task_id)
            delivered.append((record, self._delivery_content(record)))
        return delivered

    def _delivery_content(self, record: BackgroundTaskRecord) -> str:
        lines = [
            f"[background task {record.task_id}]",
            f"kind: {record.kind} | name: {record.name} | status: {record.status}",
        ]
        if record.result:
            lines.append(record.result)
        if record.error:
            lines.append(
                f"error ({record.error.get('type', 'error')}): "
                f"{record.error.get('message', '')}"
            )
        return "\n".join(lines)

    def has_pending(self) -> bool:
        """Return whether any of this manager's tasks is still active."""
        return any(
            not is_terminal(r.status) for r in self._own_records())

    def pending_summary(self) -> list[dict[str, Any]]:
        """Return a UI-friendly snapshot of this manager's active tasks."""
        return [
            {
                "task_id": r.task_id,
                "kind": r.kind,
                "name": r.name,
                "status": r.status,
                "depth": (r.payload.get("depth") or 0) + 1
                if r.kind == "subagent" else 0,
            }
            for r in self._own_records()
            if not is_terminal(r.status)
        ]

    def wait_for_idle(self, timeout: float | None = None) -> bool:
        """Wait until this manager's tasks settle.

        Only tasks owned by this manager count — on a shared engine a
        subagent must not wait for its parent's or siblings' tasks.

        Returns:
            True if owned tasks went idle, False on timeout.
        """
        import time
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.has_pending():
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(0.1)
        return True

    def cancel_all(self) -> None:
        """Cancel this manager's non-terminal tasks. Safe from any thread."""
        for record in self._own_records():
            if not is_terminal(record.status):
                self._engine.cancel(record.task_id)

    # --------------------------------------------------------- schema hook

    def transform_schemas(self, schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Inject the ``_background_execution`` flag into agentic tool schemas."""
        if not self._agentic:
            return schemas
        transformed: list[dict[str, Any]] = []
        for spec in schemas:
            fn = spec.get("function", {})
            name = fn.get("name", "")
            if not self._eligible(name):
                transformed.append(spec)
                continue
            selectable = copy.deepcopy(spec)
            params = selectable["function"].setdefault("parameters", {})
            if params.get("type", "object") != "object":
                transformed.append(spec)
                continue
            props = params.setdefault("properties", {})
            if isinstance(props, dict) and BACKGROUND_ARG not in props:
                props[BACKGROUND_ARG] = {
                    "type": "boolean",
                    "description": (
                        "Run this tool in the background and continue without "
                        "waiting for its result. The result is delivered "
                        "automatically when the task completes."
                    ),
                }
            transformed.append(selectable)
        return transformed

    def _emit_task_event(self, record: BackgroundTaskRecord) -> None:
        self._emit_engine_update(record)

    def _emit_engine_update(self, record: BackgroundTaskRecord) -> None:
        payload_dict = record.payload or {}
        role_name = str(payload_dict.get("role") or "")
        task_preview = str(payload_dict.get("task") or "").splitlines()[0][:64] if payload_dict.get("task") else ""
        data: dict[str, Any] = {
            "task_id": record.task_id,
            "kind": record.kind,
            "name": record.name,
            "role": role_name,
            "title": task_preview or record.name,
            "status": record.status,
            "background": True,
        }
        depth = payload_dict.get("depth")
        if depth is not None:
            data["depth"] = int(depth) + 1
        if is_terminal(record.status):
            preview = record.result or (record.error or {}).get("message", "")
            if preview:
                data["result_preview"] = str(preview)[:200]
        self._harness._emit("background_task", data)
        try:
            self._harness.log.append(
                "BackgroundTask", record.step, task_id=record.task_id,
                kind=record.kind, name=record.name, status=record.status)
        except Exception:
            pass
