"""SkillLoader — load skills from disk / package / URL.

Discovery order:
  1. explicit path (dir or .zip/.whl)
  2. configured skills dirs in agentverse.yaml
  3. installed `agentverse-skills-*` entry points (future marketplace)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from Services.Skills.skill import Skill


class SkillLoader:
    def __init__(self, registry: Any) -> None:   # SkillsRegistry
        self.registry = registry

    def load_dir(self, path: str | Path) -> list[Skill]:
        """Scan a directory for skill packages; register each found."""
        ...

    def load_file(self, manifest_path: str | Path) -> Skill:
        """Load a single SKILL.md / manifest.yaml."""
        ...

    def load_package(self, dist_name: str) -> Skill:
        """Load an installed pip package exposing a skill."""
        ...

    def scan_python_tools(self, skill_dir: Path) -> list[Any]:
        """Import tools.py inside a skill dir → Tool objects."""
        ...
