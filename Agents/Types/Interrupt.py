from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

HANDOFF_INTERRUPT_NAME = "handoff_to_user"


@dataclass
class InterruptRequest:
    name: str
    reason: str = ""
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class InterruptResponse:
    name: str
    response: Any = None
    resolved_by: str = "user"
