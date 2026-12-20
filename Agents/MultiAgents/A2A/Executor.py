from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .Converters import A2AConverter
from .Models import (
    A2AArtifact,
    A2AMessage,
    A2APart,
    A2ATask,
    A2ATaskState,
    A2ATaskStatus,
    InMemoryA2ATaskStore,
)

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness

AgentFactory = Callable[[str], "Harness"]


@dataclass
class _ContextEntry:
    harness: "Harness"
    lock: threading.Lock


class HarnessA2AExecutor:
    DEFAULT_MAX_CONTEXTS = 1000

    def __init__(
        self,
        agent: "Harness" | None = None,
        *,
        agent_factory: AgentFactory | None = None,
        task_store: InMemoryA2ATaskStore | None = None,
        max_contexts: int = DEFAULT_MAX_CONTEXTS,
    ) -> None:
        if max_contexts < 1:
            raise ValueError(f"max_contexts must be >= 1, got {max_contexts}")
        if (agent is None) == (agent_factory is None):
            raise ValueError("Provide exactly one of 'agent' or 'agent_factory'.")
        self.agent = agent
        self.agent_factory = agent_factory
        self.task_store = task_store or InMemoryA2ATaskStore()
        self.max_contexts = max_contexts
        self._contexts_lock = threading.Lock()
        self._contexts: OrderedDict[str, _ContextEntry] = OrderedDict()
        self._canceled_tasks: set[str] = set()

    def _acquire_harness(self, context_id: str) -> tuple["Harness", threading.Lock]:
        if self.agent_factory is None:
            assert self.agent is not None
            return self.agent, self._contexts_lock
        with self._contexts_lock:
            entry = self._contexts.get(context_id)
            if entry is None:
                entry = _ContextEntry(harness=self.agent_factory(context_id), lock=threading.Lock())
                self._contexts[context_id] = entry
                while len(self._contexts) > self.max_contexts:
                    self._contexts.popitem(last=False)
            else:
                self._contexts.move_to_end(context_id)
            return entry.harness, entry.lock

    def execute(self, message: A2AMessage) -> A2ATask:
        context_id = message.context_id or message.message_id
        task = A2ATask(
            context_id=context_id,
            status=A2ATaskStatus(state=A2ATaskState.SUBMITTED),
            history=[message],
        )
        self.task_store.save(task)
        prompt = A2AConverter.message_to_prompt(message)
        if not prompt:
            task.status = A2ATaskStatus(
                state=A2ATaskState.FAILED,
                message=A2AConverter.text_to_message(
                    "Empty A2A message payload", role="agent", context_id=context_id, task_id=task.id
                ),
            )
            self.task_store.save(task)
            return task

        task.status = A2ATaskStatus(state=A2ATaskState.WORKING)
        self.task_store.save(task)

        harness, lock = self._acquire_harness(context_id)
        with lock:
            if task.id in self._canceled_tasks:
                task.status = A2ATaskStatus(state=A2ATaskState.CANCELED)
                self.task_store.save(task)
                return task
            try:
                result = harness.run(prompt)
                if task.id in self._canceled_tasks:
                    task.status = A2ATaskStatus(state=A2ATaskState.CANCELED)
                    self.task_store.save(task)
                    return task
                text = (result.text or "").strip()
                artifact = A2AArtifact(
                    name="agent_response",
                    parts=[A2APart(kind="text", text=text)],
                    append=False,
                    last_chunk=True,
                )
                task.artifacts.append(artifact)
                reply_msg = A2AConverter.text_to_message(
                    text, role="agent", context_id=context_id, task_id=task.id
                )
                task.history.append(reply_msg)
                state = (
                    A2ATaskState.COMPLETED
                    if result.status in ("done", "completed")
                    else A2ATaskState.FAILED
                )
                task.status = A2ATaskStatus(state=state, message=reply_msg, timestamp=time.time())
            except Exception as exc:
                err_msg = A2AConverter.text_to_message(
                    f"Agent execution failed: {exc}", role="agent", context_id=context_id, task_id=task.id
                )
                task.status = A2ATaskStatus(state=A2ATaskState.FAILED, message=err_msg, timestamp=time.time())
            self.task_store.save(task)
            return task

    def stream_execute(self, message: A2AMessage) -> Iterator[dict[str, Any]]:
        context_id = message.context_id or message.message_id
        task = A2ATask(
            context_id=context_id,
            status=A2ATaskStatus(state=A2ATaskState.WORKING),
            history=[message],
        )
        self.task_store.save(task)
        yield {"kind": "status-update", "taskId": task.id, "contextId": context_id, "status": task.status.to_dict()}
        completed_task = self.execute(message)
        for artifact in completed_task.artifacts:
            yield {
                "kind": "artifact-update",
                "taskId": completed_task.id,
                "contextId": completed_task.context_id,
                "artifact": artifact.to_dict(),
            }
        yield {
            "kind": "status-update",
            "taskId": completed_task.id,
            "contextId": completed_task.context_id,
            "status": completed_task.status.to_dict(),
            "final": True,
        }

    def get_task(self, task_id: str) -> A2ATask | None:
        return self.task_store.get(task_id)

    def cancel_task(self, task_id: str) -> A2ATask | None:
        self._canceled_tasks.add(task_id)
        task = self.task_store.get(task_id)
        if task is None:
            return None
        if task.status.state not in (A2ATaskState.COMPLETED, A2ATaskState.FAILED, A2ATaskState.CANCELED):
            task.status = A2ATaskStatus(
                state=A2ATaskState.CANCELED,
                message=A2AConverter.text_to_message("Task canceled", role="agent", context_id=task.context_id, task_id=task.id),
                timestamp=time.time(),
            )
            self.task_store.save(task)
        return task
