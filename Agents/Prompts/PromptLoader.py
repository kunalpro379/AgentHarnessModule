"""Lazy, on-demand prompt loader for `.agents/prompts/`.

NEVER bulk-injects all prompts into the LLM context. Exposes lightweight
catalog search and single-prompt loading so both the main agent and any
dynamically spawned agents can discover and pull only the exact prompt
they need for the current task.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PROMPTS_DIR = Path(".agents") / "prompts"


@dataclass
class PromptEntry:
    id: str
    name: str
    category: str
    subcategory: str
    description: str
    tags: list[str] = field(default_factory=list)
    path: Path = field(default_factory=Path)
    bytes: int = 0

    def to_summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "subcategory": self.subcategory,
            "description": self.description,
            "tags": self.tags,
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


class PromptLoader:
    """Indexes categorized prompt files and loads full text only on demand."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else DEFAULT_PROMPTS_DIR
        self._index: dict[str, PromptEntry] | None = None

    def refresh(self) -> dict[str, PromptEntry]:
        entries: dict[str, PromptEntry] = {}
        if not self.root.exists():
            self._index = entries
            return entries

        manifest = self.root / "INDEX.json"
        if manifest.exists():
            try:
                raw = json.loads(manifest.read_text(encoding="utf-8"))
                for item in raw:
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    p = Path(item.get("path") or (self.root / f"{item['id']}.md"))
                    entries[item["id"]] = PromptEntry(
                        id=item["id"],
                        name=str(item.get("name") or item["id"]),
                        category=str(item.get("category") or "general"),
                        subcategory=str(item.get("subcategory") or "default"),
                        description=str(item.get("description") or ""),
                        tags=list(item.get("tags") or []),
                        path=p,
                        bytes=int(item.get("bytes") or 0),
                    )
            except Exception:
                pass

        # Pick up any manually added markdown prompts not in INDEX.json
        for md in sorted(self.root.rglob("*.md")):
            if md.name.upper() == "README.MD":
                continue
            rel = md.relative_to(self.root).with_suffix("").as_posix()
            if rel in entries:
                continue
            parts = rel.split("/")
            cat = parts[0] if len(parts) >= 2 else "general"
            subcat = parts[1] if len(parts) >= 3 else "default"
            try:
                meta, _ = _parse_frontmatter(md.read_text(encoding="utf-8", errors="replace")[:2000])
            except Exception:
                meta = {}
            pid = str(meta.get("id") or rel)
            entries[pid] = PromptEntry(
                id=pid,
                name=str(meta.get("name") or md.stem.replace("-", " ").title()),
                category=str(meta.get("category") or cat),
                subcategory=str(meta.get("subcategory") or subcat),
                description=str(meta.get("description") or ""),
                tags=list(meta.get("tags") or []),
                path=md,
                bytes=md.stat().st_size,
            )

        self._index = entries
        return entries

    @property
    def index(self) -> dict[str, PromptEntry]:
        if self._index is None:
            return self.refresh()
        return self._index

    def categories(self) -> dict[str, list[str]]:
        tree: dict[str, set[str]] = {}
        for e in self.index.values():
            tree.setdefault(e.category, set()).add(e.subcategory)
        return {k: sorted(v) for k, v in sorted(tree.items())}

    def list(self, category: str | None = None, subcategory: str | None = None) -> list[dict[str, Any]]:
        out = []
        for e in self.index.values():
            if category and e.category != category:
                continue
            if subcategory and e.subcategory != subcategory:
                continue
            out.append(e.to_summary())
        out.sort(key=lambda x: (x["category"], x["subcategory"], x["name"]))
        return out

    def search(self, query: str, category: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        tokens = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if len(t) > 1]
        scored: list[tuple[int, PromptEntry]] = []
        for e in self.index.values():
            if category and e.category != category:
                continue
            if not tokens:
                scored.append((1, e))
                continue
            hay = f"{e.id} {e.name} {e.category} {e.subcategory} {e.description} {' '.join(e.tags)}".lower()
            score = 0
            for t in tokens:
                if t in e.id.lower():
                    score += 4
                if t in [x.lower() for x in e.tags]:
                    score += 3
                if t in e.name.lower():
                    score += 3
                if t in hay:
                    score += 1
            if score > 0:
                scored.append((score, e))
        scored.sort(key=lambda pair: (-pair[0], pair[1].id))
        return [{**e.to_summary(), "score": s} for s, e in scored[: max(1, limit)]]

    def load(self, prompt_id: str, *, include_frontmatter: bool = False, max_chars: int = 24000) -> dict[str, Any]:
        key = prompt_id.strip().strip("/").removesuffix(".md")
        entry = self.index.get(key)
        if entry is None:
            # Fuzzy fallback on exact basename
            entry = next((e for e in self.index.values() if e.id.endswith(f"/{key}") or e.path.stem == key), None)
        if entry is None or not entry.path.exists():
            raise KeyError(f"Prompt not found: {prompt_id}")
        raw = entry.path.read_text(encoding="utf-8", errors="replace")
        meta, body = _parse_frontmatter(raw)
        content = raw if include_frontmatter else body
        truncated = len(content) > max_chars
        if truncated:
            content = content[:max_chars] + "\n\n... [truncated]"
        return {
            **entry.to_summary(),
            "meta": meta,
            "content": content,
            "truncated": truncated,
        }

    def compact_catalog_hint(self) -> str:
        """Tiny 2-line system hint listing only categories (NOT prompt bodies!)."""
        cats = self.categories()
        if not cats:
            return ""
        summary = ", ".join(f"{c} ({len(subs)} sub)" for c, subs in cats.items())
        return (
            f"On-demand prompt library available ({len(self.index)} prompts across: {summary}). "
            "Use search_prompts / load_prompt only when you need a specialist system prompt."
        )


_DEFAULT_LOADER = PromptLoader()


def list_library_prompts(category: str | None = None, subcategory: str | None = None) -> list[dict[str, Any]]:
    return _DEFAULT_LOADER.list(category=category, subcategory=subcategory)


def search_library_prompts(query: str, category: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    return _DEFAULT_LOADER.search(query, category=category, limit=limit)


def load_library_prompt(prompt_id: str, max_chars: int = 24000) -> dict[str, Any]:
    return _DEFAULT_LOADER.load(prompt_id, max_chars=max_chars)


def register_prompt_loader_tools(harness: Any, loader: PromptLoader | None = None) -> None:
    """Register lightweight lazy prompt discovery tools on a harness."""
    from Agents.HITL.Permission import Risk
    from Agents.Tools.BaseTool import ToolOutput

    pl = loader or _DEFAULT_LOADER

    def list_prompt_categories() -> ToolOutput:
        """List all categories and subcategories in the lazy-loaded prompt library."""
        return ToolOutput(json.dumps({"total": len(pl.index), "categories": pl.categories()}, indent=2))

    def search_prompts(query: str, category: str = "", limit: int = 8) -> ToolOutput:
        """Search the prompt library by use case or keyword WITHOUT loading full prompt bodies.

        Args:
            query: Keywords describing the role or task (e.g. 'cli coding', 'deep research', 'ui design').
            category: Optional category filter (e.g. 'coding', 'ui-and-apps', 'research-and-web').
            limit: Maximum results to return (default 8).
        """
        results = pl.search(query, category=category or None, limit=limit)
        return ToolOutput(json.dumps({"matches": results}, indent=2))

    def load_prompt_by_id(prompt_id: str, max_chars: int = 16000) -> ToolOutput:
        """Load a single prompt's full instructions on demand by its ID.

        Args:
            prompt_id: Prompt ID returned by search_prompts (e.g. 'coding/cli-agents/terminal-engineer').
            max_chars: Max characters to load to protect context budget (default 16000).
        """
        try:
            data = pl.load(prompt_id, max_chars=max_chars)
            return ToolOutput(json.dumps(data, indent=2))
        except Exception as exc:
            return ToolOutput(str(exc), is_error=True)

    harness.tools.register(list_prompt_categories, name="list_prompt_categories", risk=Risk.READ)
    harness.tools.register(search_prompts, name="search_prompts", risk=Risk.READ)
    harness.tools.register(load_prompt_by_id, name="load_prompt", risk=Risk.READ)
