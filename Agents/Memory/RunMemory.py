from __future__ import annotations

import json
import time
from pathlib import Path

from Agents.Types.Messages import ToolCall


class RunMemory:
    def __init__(self, path: str | Path, max_runs: int = 200):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_runs = max_runs

    def record(self, task: str, status: str, steps: int,
               files_changed: list[str] | None = None,
               summary: str = "") -> None:
        entry = {"t": round(time.time(), 3), "task": task, "status": status,
                 "steps": steps, "files": files_changed or [], "summary": summary[:500]}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._trim()

    def _trim(self) -> None:
        if not self.path.exists():
            return
        lines = self.path.read_text(encoding="utf-8").splitlines()
        if len(lines) > self.max_runs:
            self.path.write_text("\n".join(lines[-self.max_runs:]) + "\n",
                                 encoding="utf-8")

    def all(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    @staticmethod
    def _tokens(text: str) -> set[str]:
        import re
        return set(re.findall(r"\w+", text.lower()))

    def recall_similar(self, task: str, limit: int = 5) -> list[dict]:
        words = self._tokens(task)
        if not words:
            return []
        scored = []
        for entry in self.all():
            score = len(words & self._tokens(entry.get("task", "") + " " +
                                             entry.get("summary", "")))
            if score:
                scored.append((score, entry))
        scored.sort(key=lambda kv: -kv[0])
        return [e for _, e in scored[:limit]]

    def render_similar(self, task: str, limit: int = 3) -> str:
        runs = self.recall_similar(task, limit)
        if not runs:
            return ""
        lines = ["Similar past runs:"]
        for r in runs:
            lines.append(f"- [{r.get('status')}] {r.get('task', '')[:100]} "
                         f"(files: {', '.join(r.get('files', [])[:5]) or 'none'})")
        return "\n".join(lines)
