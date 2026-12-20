"""PatternRegistry — name → AgenticPattern factory (Registry pattern).

Config says `pattern: "react"`; registry resolves the class and
instantiates with its config dict.
"""
from __future__ import annotations

from typing import Any, Callable

from Agents.Patterns.base import AgenticPattern

PatternFactory = Callable[[dict[str, Any]], AgenticPattern]


class PatternRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, PatternFactory] = {}
        self._instances: dict[str, AgenticPattern] = {}

    def register(self, key: str, factory: PatternFactory) -> None:
        """factory(config_dict) -> AgenticPattern instance."""
        ...

    def register_class(self, key: str, cls: type[AgenticPattern]) -> None:
        """Convenience: cls(**config) construction."""
        ...

    def create(self, key: str, config: dict[str, Any] | None = None) -> AgenticPattern:
        """Instantiate (cached when config is empty)."""
        ...

    def keys(self) -> list[str]: ...
    def describe(self, key: str) -> dict[str, Any]:
        """Metadata for UI/docs: name, description, config schema."""
        ...
