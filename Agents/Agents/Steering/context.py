from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SteeringContext:
    data: dict[str, Any] = field(default_factory=dict)

    def update(self, **kv: Any) -> None:
        self.data.update(kv)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


class SteeringContextProvider:
    """Supplies context callbacks keyed by hook event kind."""

    def context_callbacks(self) -> dict[str, Any]:
        return {}
