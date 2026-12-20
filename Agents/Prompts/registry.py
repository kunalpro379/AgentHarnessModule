"""PromptRegistry — name → PromptTemplate lookup (Registry pattern)."""
from __future__ import annotations

from Agents.Prompts.template import PromptTemplate


class PromptRegistry:
    def __init__(self) -> None:
        self._templates: dict[str, PromptTemplate] = {}
        self._dirs: list[str] = []

    def register(self, template: PromptTemplate) -> None:
        """Register under template.name."""
        ...

    def register_dir(self, path: str) -> int:
        """Scan a dir for *.prompt / *.j2 templates; returns count loaded."""
        ...

    def get(self, key: str) -> PromptTemplate:
        """Raises PromptNotFound. Falls back to file path if key looks like one."""
        ...

    def keys(self) -> list[str]: ...


class PromptNotFound(KeyError):
    pass
