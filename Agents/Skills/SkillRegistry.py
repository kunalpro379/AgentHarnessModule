from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    directory: Path
    category: str = "general"

    @property
    def skill_md(self) -> Path:
        return self.directory / "SKILL.md"


_FM_FIELD = re.compile(r"^(name|description)\s*:\s*(.+)$", re.M)


class SkillRegistry:
    """Discovers agent skills from one or more .agents/skills/<name>/SKILL.md roots."""

    def __init__(self, root: str | Path | Iterable[str | Path]):
        if isinstance(root, (str, Path)):
            self.roots = [Path(root)]
        else:
            self.roots = [Path(r) for r in root]
        self.root = self.roots[0]

    def list(self) -> list[Skill]:
        by_name: dict[str, Skill] = {}
        for root in self.roots:
            if not root.is_dir():
                continue
            for skill_md in sorted(root.rglob("SKILL.md")):
                rel_parts = skill_md.relative_to(root).parts
                if any(part.startswith(".") or part == "node_modules" for part in rel_parts):
                    continue
                name, description = self._parse(skill_md)
                resolved_name = name or skill_md.parent.name
                if len(rel_parts) >= 3:
                    category = rel_parts[0].lower()
                else:
                    category = "finance" if resolved_name.lower().startswith("finance-") else "general"
                key = resolved_name.lower()
                if key not in by_name:
                    by_name[key] = Skill(resolved_name, description, skill_md.parent, category=category)
        return sorted(by_name.values(), key=lambda s: s.name.lower())

    def get(self, name: str) -> Skill | None:
        wanted = name.strip().lower()
        for skill in self.list():
            if skill.name.lower() == wanted or skill.directory.name.lower() == wanted:
                return skill
        return None

    def match(self, query: str, top_k: int = 8) -> list[tuple[int, Skill]]:
        tokens = [t for t in re.split(r"\W+", (query or "").lower()) if len(t) > 1]
        skills = self.list()
        if not tokens:
            return [(1, s) for s in skills[:top_k]]
        scored: list[tuple[int, Skill]] = []
        for s in skills:
            hay = f"{s.name} {s.description}".lower()
            score = sum(3 if t in s.name.lower() else 1 for t in tokens if t in hay)
            if score > 0:
                scored.append((score, s))
        scored.sort(key=lambda item: (-item[0], item[1].name.lower()))
        return scored[:top_k]

    def load(self, skill: Skill) -> str:
        parts = [skill.skill_md.read_text(encoding="utf-8", errors="replace").strip()]
        siblings = sorted(p.name for p in skill.directory.iterdir()
                          if p.is_file() and p.name != "SKILL.md")
        if siblings:
            parts.append("\nOther files in this skill directory "
                         "(read them with read_file when needed):\n"
                         + "\n".join(f"- {skill.directory / s}" for s in siblings))
        return "\n".join(parts)

    @staticmethod
    def _parse(path: Path) -> tuple[str, str]:
        text = path.read_text(encoding="utf-8", errors="replace")
        name = description = ""
        if text.startswith("---"):
            end = text.find("\n---", 3)
            if end != -1:
                for match in _FM_FIELD.finditer(text[3:end]):
                    if match.group(1) == "name":
                        name = match.group(2).strip().strip('"\'')
                    else:
                        description = match.group(2).strip().strip('"\'')
        if not description:
            for line in text.splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith(("#", "---", "name:", "description:")):
                    description = stripped
                    break
        return name, description
