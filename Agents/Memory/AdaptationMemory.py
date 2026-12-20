from __future__ import annotations

import time
from pathlib import Path

from .AgentMemory import AgentMemory
from .Records.Episode import Episode
from .Writing.Writer import MemoryEvent

from ..Adaptation.Config.SweepConfig import SweepConfig


class AdaptationMemoryBridge:
    def __init__(self, config: SweepConfig, memory: AgentMemory | None = None):
        self.config = config
        self.memory = memory or self._load()

    def _load(self) -> AgentMemory:
        path = self.config.memory_path
        if path.is_file():
            return AgentMemory.load(path)
        return AgentMemory(vector_index=str(path.parent / "vector_index"))

    def record(self, domain: str, task_id: str, notes: str, deliverable: str) -> None:
        text = f"Harness adaptation for {domain}/{task_id}: {notes}\nDeliverable summary: {deliverable[:2000]}"
        self.memory.observe(MemoryEvent(
            text=text,
            source="harness-square",
            t=time.time(),
            reward=1.0 if deliverable.strip() else 0.0,
            entities=[domain, task_id],
        ))
        self.memory.record_step(Episode(
            state=f"{domain}/{task_id}",
            action="adapt-harness",
            observation=notes[:1000],
            reward=1.0 if deliverable.strip() else 0.0,
            t=time.time(),
            task=task_id,
            entity=domain,
        ))
        self.memory.end_task(task_id)
        self.config.memory_path.parent.mkdir(parents=True, exist_ok=True)
        self.memory.save(self.config.memory_path)

    def project_memory_entry(self, domain: str, task_id: str, notes: str) -> dict:
        return {
            "key": f"harness-square/{domain}/{task_id}",
            "value": notes,
            "tags": ["harness-square", domain],
            "t": time.time(),
        }
