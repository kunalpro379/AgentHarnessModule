from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from Agents.Memory.Records.Ids import new_id


@dataclass
class Fact:
    subject: str
    attribute: str
    value: str
    t: float
    confidence: float = 0.9
    source: str = "user"
    status: Literal["active", "superseded", "deleted"] = "active"
    valid_to: float | None = None
    superseded_by: str | None = None
    support: int = 1
    valid_from: float | None = None
    id: str = field(default_factory=lambda: new_id("f"))

    @property
    def key(self) -> tuple[str, str]:
        return (self.subject, self.attribute)

    def text(self) -> str:
        return f"{self.subject} {self.attribute}: {self.value}"
