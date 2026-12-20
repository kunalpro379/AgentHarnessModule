from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AgentResult:
    status: str
    text: str = ""
    steps: int = 0
    events_path: str = ""
    trace_summary: dict = field(default_factory=dict)
