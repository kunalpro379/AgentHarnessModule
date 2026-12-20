from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AgentState:
    task: str = ""
    workspace: Path = Path(".")
    step: int = 0
    plan: Any = None
    extra: dict = field(default_factory=dict)
