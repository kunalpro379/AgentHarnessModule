from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import PatternResult, bounded, now_ms

StepFn = Callable[[Any, list[dict]], Any]


class DurableRunner:
    """D5 Durable execution — step checkpointing, resume, budget caps."""

    name = "durable_execution"

    def __init__(self, workspace: str | Path, run_id: str | None = None,
                 max_steps: int = 50, max_seconds: float = 600.0,
                 budget_tokens: int = 0):
        self.dir = Path(workspace) / ".agent_runs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or f"run_{uuid.uuid4().hex[:12]}"
        self.checkpoint_path = self.dir / f"{self.run_id}.jsonl"
        self.max_steps = bounded(max_steps, 1, 1000, 50)
        self.max_seconds = max_seconds
        self.budget_tokens = budget_tokens

    def _load(self) -> dict[str, Any]:
        state = {"run_id": self.run_id, "steps": [], "done": False}
        if self.checkpoint_path.exists():
            for line in self.checkpoint_path.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if rec.get("type") == "step":
                    state["steps"].append(rec["data"])
                elif rec.get("type") == "done":
                    state["done"] = True
                    state["output"] = rec.get("data")
        return state

    def _append(self, rec: dict[str, Any]) -> None:
        with self.checkpoint_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    def run(self, task: Any, step_fn: StepFn | None = None,
            steps_provider: list | None = None, **kwargs: Any) -> PatternResult:
        state = self._load()
        if state.get("done"):
            return PatternResult(success=True, output=state.get("output"),
                                 steps=state["steps"],
                                 metadata={"resumed": True, "cached": True})

        plan = steps_provider or ([task] if not isinstance(task, list) else task)
        done = len(state["steps"])
        started = time.time()
        tokens_used = 0

        for idx in range(done, min(len(plan), self.max_steps)):
            if time.time() - started > self.max_seconds:
                return PatternResult(success=False, error="time budget exceeded",
                                     steps=state["steps"],
                                     metadata={"resumable": True})
            item = plan[idx]
            try:
                out = step_fn(item, state["steps"]) if step_fn else item
            except Exception as exc:
                rec = {"index": idx, "input": str(item)[:500], "ok": False,
                       "error": str(exc), "ts": now_ms()}
                state["steps"].append(rec)
                self._append({"type": "step", "data": rec})
                return PatternResult(success=False, error=str(exc),
                                     steps=state["steps"],
                                     metadata={"resumable": True})

            usage = 0
            if isinstance(out, dict):
                usage = int(out.get("usage", {}).get("total_tokens", 0)
                            if isinstance(out.get("usage"), dict) else 0)
            tokens_used += usage
            if self.budget_tokens and tokens_used > self.budget_tokens:
                return PatternResult(success=False, error="token budget exceeded",
                                     steps=state["steps"],
                                     metadata={"resumable": True})

            rec = {"index": idx, "input": str(item)[:500], "ok": True,
                   "output": str(out)[:2000], "ts": now_ms()}
            state["steps"].append(rec)
            self._append({"type": "step", "data": rec})
            done = idx + 1

        if done >= len(plan):
            self._append({"type": "done", "data": state["steps"][-1].get("output")})
            return PatternResult(success=True,
                                 output=state["steps"][-1].get("output") if state["steps"] else None,
                                 steps=state["steps"],
                                 metadata={"resumed": done > 0})
        return PatternResult(success=False, error="incomplete plan",
                             steps=state["steps"], metadata={"resumable": True})
