from __future__ import annotations

from dataclasses import dataclass, field

from .Ids import new_id


@dataclass
class Episode:
    state: str
    action: str
    observation: str
    reward: float
    t: float
    task: str = ""
    session: int = 0
    entity: str = ""
    id: str = field(default_factory=lambda: new_id("ep"))

    def text(self) -> str:
        return (f"{self.state} | action: {self.action} | result: {self.observation} "
                f"| reward: {self.reward:+.0f}")
