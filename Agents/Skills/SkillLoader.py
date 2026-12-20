"""Lazy, on-demand skill loader for `.agents/skills/` and `Agents/Skills/`.

NEVER bulk-injects all skill contents into the LLM context. Indexes SKILL.md
frontmatter metadata (name, category, subcategory, description, tags) so agents
can discover and load only the exact skill needed for the current task.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_SKILL_ROOTS = (Path(".agents") / "skills", Path("Agents") / "Skills")


@dataclass
class SkillEntry:
    id: str
    name: str
    category: str
    description: str
    tags: list[str] = field(default_factory=list)
    path: Path = field(default_factory=Path)
    source: str = "workspace"
    bytes: int = 0

    def to_summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "description": self.description,
            "tags": self.tags,
            "source": self.source,
            "bytes": self.bytes,
        }


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta: dict[str, Any] = {}
    for line in parts[1].splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if v.startswith("[") and v.endswith("]"):
            meta[k] = [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
        else:
            meta[k] = v.strip("'\"")
    return meta, parts[2].lstrip("\r\n")


class SkillLoader:
    """Indexes categorized SKILL.md files and loads full bodies only on demand."""

    def __init__(self, roots: tuple[Path, ...] | None = None) -> None:
        self.roots = roots or DEFAULT_SKILL_ROOTS
        self._index: dict[str, SkillEntry] | None = None

    def refresh(self) -> dict[str, SkillEntry]:
        entries: dict[str, SkillEntry] = {}
        for root in self.roots:
            if not root.exists():
                continue
            source = "workspace" if ".agents" in str(root) else "builtin"
            for md in sorted(root.rglob("SKILL.md")):
                rel_parent = md.parent.relative_to(root).as_posix()
                parts = rel_parent.split("/")
                slug = parts[-1]
                fallback_cat = parts[0] if len(parts) >= 2 else "general"
                try:
                    raw = md.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                meta, body = _parse_frontmatter(raw)
                name = str(meta.get("name") or slug)
                desc = str(meta.get("description") or "")
                if not desc:
                    for line in body.splitlines():
                        s = line.strip()
                        if s and not s.startswith("#"):
                            desc = s[:180]
                            break
                cat = str(meta.get("category") or fallback_cat)
                tags = list(meta.get("tags") or [])
                sid = str(meta.get("id") or rel_parent)
                if sid not in entries:
                    entries[sid] = SkillEntry(
                        id=sid,
                        name=name,
                        category=cat,
                        description=desc,
                        tags=tags,
                        path=md,
                        source=source,
                        bytes=len(raw.encode("utf-8")),
                    )
        self._index = entries
        return entries

    @property
    def index(self) -> dict[str, SkillEntry]:
        if self._index is None:
            return self.refresh()
        return self._index

    def categories(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for e in self.index.values():
            counts[e.category] = counts.get(e.category, 0) + 1
        return dict(sorted(counts.items()))

    def list(self, category: str | None = None) -> list[dict[str, Any]]:
        out = [e.to_summary() for e in self.index.values() if not category or e.category == category]
        out.sort(key=lambda x: (x["category"], x["name"]))
        return out

    def search(self, query: str, category: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        tokens = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) > 1]
        scored: list[tuple[int, SkillEntry]] = []
        for e in self.index.values():
            if category and e.category != category:
                continue
            if not tokens:
                scored.append((1, e))
                continue
            hay = f"{e.id} {e.name} {e.category} {e.description} {' '.join(e.tags)}".lower()
            score = 0
            for t in tokens:
                if t in e.name.lower():
                    score += 4
                if t in [x.lower() for x in e.tags]:
                    score += 3
                if t in e.category.lower():
                    score += 2
                if t in hay:
                    score += 1
            if score > 0:
                scored.append((score, e))
        scored.sort(key=lambda pair: (-pair[0], pair[1].id))
        return [{**e.to_summary(), "score": s} for s, e in scored[: max(1, limit)]]

    def load(self, skill_id: str, *, max_chars: int = 20000) -> dict[str, Any]:
        key = skill_id.strip().strip("/")
        entry = self.index.get(key)
        if entry is None:
            entry = next(
                (e for e in self.index.values() if e.name == key or e.id.endswith(f"/{key}")),
                None,
            )
        if entry is None or not entry.path.exists():
            raise KeyError(f"Skill not found: {skill_id}")
        raw = entry.path.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        truncated = len(body) > max_chars
        if truncated:
            body = body[:max_chars] + "\n\n... [truncated]"
        return {**entry.to_summary(), "meta": meta, "content": body, "truncated": truncated}

    def compact_catalog_hint(self) -> str:
        cats = self.categories()
        if not cats:
            return ""
        summary = ", ".join(f"{c} ({n})" for c, n in cats.items())
        return (
            f"On-demand skills library available ({len(self.index)} skills across: {summary}). "
            "Use search_skills / load_skill only when a task needs that skill."
        )


_DEFAULT_SKILL_LOADER = SkillLoader()


def list_library_skills(category: str | None = None) -> list[dict[str, Any]]:
    return _DEFAULT_SKILL_LOADER.list(category=category)


def search_library_skills(query: str, category: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    return _DEFAULT_SKILL_LOADER.search(query, category=category, limit=limit)


def load_library_skill(skill_id: str, max_chars: int = 20000) -> dict[str, Any]:
    return _DEFAULT_SKILL_LOADER.load(skill_id, max_chars=max_chars)


def register_skill_loader_tools(harness: Any, loader: SkillLoader | None = None) -> None:
    """Register lightweight lazy skill discovery tools on a harness."""
    from Agents.HITL.Permission import Risk
    from Agents.Tools.BaseTool import ToolOutput

    sl = loader or _DEFAULT_SKILL_LOADER

    def list_skill_categories() -> ToolOutput:
        """List skill categories and counts in the lazy-loaded skill library."""
        return ToolOutput(json.dumps({"total": len(sl.index), "categories": sl.categories()}, indent=2))

    def search_skills(query: str, category: str = "", limit: int = 8) -> ToolOutput:
        """Search available skills by keyword or category WITHOUT loading full skill contents.

        Args:
            query: Keywords describing the capability needed (e.g. 'debugging', 'ui design', 'deep research').
            category: Optional category filter.
            limit: Maximum results to return (default 8).
        """
        results = sl.search(query, category=category or None, limit=limit)
        return ToolOutput(json.dumps({"matches": results}, indent=2))

    def load_skill_by_id(skill_id: str, max_chars: int = 16000) -> ToolOutput:
        """Load a single skill's SKILL.md instructions on demand.

        Args:
            skill_id: Skill ID or name returned by search_skills.
            max_chars: Max characters to load (default 16000).
        """
        try:
            data = sl.load(skill_id, max_chars=max_chars)
            return ToolOutput(json.dumps(data, indent=2))
        except Exception as exc:
            return ToolOutput(str(exc), is_error=True)

    harness.tools.register(list_skill_categories, name="list_skill_categories", risk=Risk.READ)
    harness.tools.register(search_skills, name="search_skills", risk=Risk.READ)
    harness.tools.register(load_skill_by_id, name="load_skill", risk=Risk.READ)
