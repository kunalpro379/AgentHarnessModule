from __future__ import annotations

from dataclasses import dataclass, field

from Agents.Memory.Records.Ids import new_id


@dataclass
class Procedure:
    trigger: str
    error: str
    steps: list[str]
    support: int = 1
    entities: list[str] = field(default_factory=list)
    successes: int = 0
    failures: int = 0
    id: str = field(default_factory=lambda: new_id("p"))

    @property
    def success_rate(self) -> float:
        return (self.successes + 1) / (self.successes + self.failures + 2)

    def instantiate(self, entity: str) -> list[str]:
        return [s.format(entity=entity) for s in self.steps]

    def text(self) -> str:
        steps = ", then ".join(f"`{s}`" for s in self.steps)
        return (f"rule: when `{self.trigger}` fails with {self.error}, run {steps} and retry "
                f"(from {self.support} episodes over {len(self.entities)} projects)")
