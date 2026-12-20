"""RunLedger — Tracks rollouts, proposal stages, duplicate labels, budgets, and latency/token stats."""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List


@dataclass
class LedgerEntry:
    task_id: str
    kind: str       # rollout | stage | promotion
    label: str
    status: str     # ok | error | blocked
    duration_ms: float = 0.0
    notes: str = ""
    timestamp: float = field(default_factory=time.time)


class RunLedger:
    """Enforces Harness² budget & uniqueness invariants and persists ledger.jsonl."""

    def __init__(self, ledger_path: Path, max_rollouts_per_task: int = 16):
        self.path = Path(ledger_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_rollouts_per_task = max_rollouts_per_task
        self._seen_labels: Dict[str, set[str]] = {}
        self._rollout_counts: Dict[str, int] = {}

    def can_rollout(self, task_id: str) -> bool:
        return self._rollout_counts.get(task_id, 0) < self.max_rollouts_per_task

    def record(self, task_id: str, kind: str, label: str, status: str, duration_ms: float = 0.0, notes: str = "") -> LedgerEntry:
        seen = self._seen_labels.setdefault(task_id, set())
        unique_key = f"{kind}:{label}"
        if unique_key in seen:
            notes = f"[duplicate-label] {notes}".strip()
        seen.add(unique_key)
        if kind == "rollout":
            self._rollout_counts[task_id] = self._rollout_counts.get(task_id, 0) + 1

        entry = LedgerEntry(
            task_id=task_id,
            kind=kind,
            label=label,
            status=status,
            duration_ms=round(duration_ms, 2),
            notes=notes[:500],
        )
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry)) + "\n")
        return entry

    def read_all(self, limit: int = 200) -> List[Dict]:
        if not self.path.is_file():
            return []
        rows: List[Dict] = []
        for raw in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            if raw.strip():
                try:
                    rows.append(json.loads(raw))
                except ValueError:
                    continue
        return rows[-limit:]
