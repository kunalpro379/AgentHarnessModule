from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from Agents.Memory.AgentMemory import AgentMemory
from Agents.Memory.Consolidation.Consolidator import error_signature
from Agents.Memory.Records.Episode import Episode
from Agents.Memory.Writing.Writer import MemoryEvent
from Agents.Storage.EventLog import Event


@dataclass
class MemoryHook:
    memory: AgentMemory
    state: Any
    task_id: Callable[[], str] | None = None
    session: Callable[[], int] = lambda: 1
    clock: Callable[[], float] = lambda: 1.0
    entity_of: Callable[[str, dict], str] = lambda name, args: str(next(iter(args.values()), ""))
    reward_of: Callable[[str, dict, str, bool], float] | None = None
    pending: dict = None
    current: str | None = None

    def __post_init__(self) -> None:
        self.pending = {}
        self.task_id = self.task_id or (
            lambda: f"task{len(self.memory.episodes.tasks()) + 1}")
        self.reward_of = self.reward_of or (
            lambda name, args, content, is_error: -1.0 if is_error else 1.0)

    def __call__(self, ev: Event) -> None:
        d: dict[str, Any] = ev.data
        if ev.type == "UserMessage" and d.get("kind") != "feedback":
            if ev.step == 0:
                self.current = self.task_id()
            self.memory.observe(MemoryEvent(d["content"], "user", self.clock()))
        elif ev.type == "ToolCall":
            self.pending[d["id"]] = (d["name"], d["arguments"])
        elif ev.type == "ToolResult":
            name, args = self.pending.pop(d["id"], (d["name"], {}))
            entity = self.entity_of(name, args)
            action = f"{name} {' '.join(str(v) for v in args.values())}".strip()
            reward = self.reward_of(name, args, d["content"], d["is_error"])
            self.memory.record_step(Episode(
                self.state.task, action, d["content"], reward, self.clock(),
                self.current or self.task_id(), self.session(), entity))
            self.state.extra["last_error"] = error_signature(d["content"]) or ""
        elif ev.type == "Final":
            self.close_task()

    def close_task(self) -> None:
        if self.current is not None:
            self.memory.end_task(self.current)
            self.current = None
        self.state.extra.pop("last_error", None)
