"""SkillsRegistry — name → Skill lookup (Registry + Prototype patterns).

Skills are cloned per-agent binding so per-instance state never leaks
between agents using the same skill.
"""
from __future__ import annotations

import copy
from typing import Any

from Services.Skills.skill import Skill


class SkillsRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        """Register under manifest.name."""
        ...

    def get(self, key: str) -> Skill:
        """Returns a deep-ish copy safe for per-agent binding."""
        ...

    def clone_for_agent(self, key: str) -> Skill:
        """Prototype pattern: fresh instance per agent."""
        return copy.deepcopy(self.get(key))

    def keys(self) -> list[str]: ...
    def search(self, query: str, tags: list[str] | None = None) -> list[Skill]:
        """Simple tag/name search — powers a future marketplace."""
        ...
