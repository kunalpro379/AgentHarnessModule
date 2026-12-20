from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Proceed:
    type: Literal["proceed"] = "proceed"
    reason: str = ""


@dataclass(frozen=True)
class Guide:
    type: Literal["guide"] = "guide"
    reason: str = ""


@dataclass(frozen=True)
class Interrupt:
    type: Literal["interrupt"] = "interrupt"
    reason: str = ""


ToolSteeringAction = Proceed | Guide | Interrupt
ModelSteeringAction = Proceed | Guide
