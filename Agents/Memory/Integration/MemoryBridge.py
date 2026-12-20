from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from Agents.Memory.AgentMemory import AgentMemory
from Agents.Memory.Integration.MemoryBuilder import MemoryContextBuilder
from Agents.Memory.Integration.MemoryHook import MemoryHook


class MemoryBridge:
    """Attaches an AgentMemory to a running Harness without editing its loop.

    Write path:  MemoryHook subscribed to the EventLog.
    Read path:   MemoryContextBuilder replaces the ContextBuilder.
    Lifecycle:   each run() closes the open task, consolidates and persists.
    """

    def __init__(self, memory: AgentMemory, store_path: Path | None = None) -> None:
        self.memory = memory
        self.store_path = store_path
        self.hook: MemoryHook | None = None
        self.builder: MemoryContextBuilder | None = None
        self.previous_builder: Any = None
        self.previous_run: Callable | None = None
        self.log: Any = None
        self.session = 0

    @classmethod
    def attach(cls, harness: Any, memory: AgentMemory | None = None,
               store_path: str | Path | None = None,
               clock: Callable[[], float] | None = None,
               session_id: str | None = None, agent_id: str | None = None,
               **hook_kwargs: Any) -> "MemoryBridge":
        path = Path(store_path) if store_path else None
        if memory is None:
            memory = (AgentMemory.load(path, session_id=session_id,
                                       agent_id=agent_id)
                      if path and path.exists()
                      else AgentMemory(
                          vector_index=str(path.resolve().parent / "vector_index")
                          if path else None,
                          session_id=session_id, agent_id=agent_id))
        bridge = cls(memory, path)
        budget = getattr(getattr(harness, "config", None), "context_budget", 12000)
        bridge.previous_builder = harness.builder
        bridge.previous_run = harness.run
        bridge.log = harness.log
        if clock is None:
            clock = lambda: bridge.session + getattr(harness.state, "step", 0) / 1000.0
        bridge.hook = MemoryHook(memory, harness.state,
                                 session=lambda: bridge.session, clock=clock,
                                 **hook_kwargs)
        bridge.builder = MemoryContextBuilder(
            budget, memory, harness.builder.instructions, clock,
            sections=harness.builder.sections)
        harness.builder = bridge.builder
        harness.log.subscribe(bridge.hook)
        run = harness.run

        def run_then_close(task: str):
            bridge.session += 1
            try:
                return run(task)
            finally:
                bridge.hook.close_task()
                memory.end_session()
                if bridge.store_path is not None:
                    memory.save(bridge.store_path)

        harness.run = run_then_close
        return bridge

    def detach(self, harness: Any) -> None:
        if self.builder is not None and harness.builder is self.builder:
            harness.builder = self.previous_builder
        if self.hook is not None and self.hook in getattr(self.log, "subscribers", []):
            self.log.subscribers.remove(self.hook)
        if self.previous_run is not None:
            harness.run = self.previous_run

    @staticmethod
    def default_store_path(workspace: str | Path, agent_id: str = "") -> Path:
        from Agents.Paths import state_dir
        mem_dir = state_dir(workspace) / "learnings"
        if agent_id and agent_id != "base":
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in agent_id)
            mem_dir = mem_dir / "agents" / safe
        return mem_dir / "agentmem.json"
