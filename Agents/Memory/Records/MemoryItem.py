from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .Ids import new_id

Kind = Literal["episodic", "semantic", "procedural"]
Status = Literal["active", "superseded", "deleted"]
Scope = Literal["global", "project", "session"]


@dataclass
class MemoryItem:
    kind: Kind
    text: str
    t: float
    importance: float = 0.5
    confidence: float = 1.0
    scope: Scope = "global"
    source: str = "user"
    status: Status = "active"
    meta: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: new_id("m"))
