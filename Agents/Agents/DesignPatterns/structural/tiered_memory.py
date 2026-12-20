from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


class TieredMemory:
    """B6 Tiered memory — working / episodic / semantic with recall."""

    name = "tiered_memory"

    def __init__(self, workspace: str | Path):
        self.dir = Path(workspace) / ".agent_memory"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.working: dict[str, Any] = {}
        self._episodic_path = self.dir / "episodic.jsonl"
        self._semantic_path = self.dir / "semantic.json"
        self.semantic: dict[str, Any] = self._load_json(self._semantic_path, {})

    @staticmethod
    def _load_json(path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def working_set(self, **kv: Any) -> None:
        self.working.update(kv)

    def working_get(self, key: str, default: Any = None) -> Any:
        return self.working.get(key, default)

    def record_episode(self, kind: str, payload: dict[str, Any]) -> None:
        entry = {"ts": time.time(), "kind": kind, "payload": payload}
        with self._episodic_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def recall_episodes(self, kind: str | None = None,
                        limit: int = 20) -> list[dict]:
        if not self._episodic_path.exists():
            return []
        lines = self._episodic_path.read_text(encoding="utf-8").splitlines()
        out = []
        for line in reversed(lines[-500:]):
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if kind and e.get("kind") != kind:
                continue
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def remember_fact(self, key: str, value: Any) -> None:
        self.semantic[key] = value
        self._semantic_path.write_text(
            json.dumps(self.semantic, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")

    def recall(self, query: str = "", limit: int = 10) -> dict[str, Any]:
        q = query.lower()
        facts = {k: v for k, v in self.semantic.items()
                 if not q or q in str(k).lower() or q in str(v).lower()}
        episodes = [e for e in self.recall_episodes(limit=limit * 2)
                    if not q or q in json.dumps(e, ensure_ascii=False).lower()]
        return {
            "working": {k: v for k, v in self.working.items()
                        if not q or q in str(k).lower() or q in str(v).lower()},
            "facts": dict(list(facts.items())[:limit]),
            "episodes": episodes[:limit],
        }

    def section(self, max_chars: int = 4000) -> str:
        data = self.recall(limit=8)
        text = json.dumps(data, ensure_ascii=False, default=str)
        return text[:max_chars]
