from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal


class Op(str, Enum):
    ADD = "ADD"
    UPDATE = "UPDATE"
    SUPERSEDE = "SUPERSEDE"
    DELETE = "DELETE"
    NOOP = "NOOP"


@dataclass
class Claim:
    subject: str
    attribute: str
    value: str | None
    t: float
    confidence: float = 0.9
    scope: str = "project"
    kind: Literal["assert", "delete"] = "assert"
    source: str = "user"
    evidence: str = ""
