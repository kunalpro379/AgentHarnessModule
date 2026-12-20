from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class MemoryConsolidator:
    """P2-111 Memory Consolidation/Decay/Contradiction — merge, decay, dedupe."""

    name = "memory_consolidation"

    def __init__(self, decay_half_life_days: float = 30.0):
        self.decay_half_life_days = decay_half_life_days

    def decay(self, entries: list[dict]) -> list[dict]:
        now = time.time()
        out = []
        for e in entries:
            age_days = (now - float(e.get("ts", now))) / 86400.0
            weight = 0.5 ** (age_days / max(0.1, self.decay_half_life_days))
            if weight >= 0.05:
                e = dict(e)
                e["weight"] = round(weight, 3)
                out.append(e)
        return out

    def consolidate(self, entries: list[dict]) -> list[dict]:
        seen: dict[str, dict] = {}
        for e in self.decay(entries):
            key = str(e.get("key") or e.get("content", ""))[:120].lower()
            if key in seen:
                old = seen[key]
                old["count"] = old.get("count", 1) + 1
                old["ts"] = max(old.get("ts", 0), e.get("ts", 0))
                if len(str(e.get("content", ""))) > len(str(old.get("content", ""))):
                    old["content"] = e.get("content")
            else:
                seen[key] = dict(e)
                seen[key].setdefault("count", 1)
        return list(seen.values())

    def run(self, entries: list[dict], **kw: Any) -> PatternResult:
        out = self.consolidate(entries)
        return PatternResult(success=True, output=out,
                             metadata={"in": len(entries), "out": len(out)})


class MemoryRL:
    """P2-112 MemRL — reinforce memories that led to success, decay failures."""

    name = "memory_rl"

    def __init__(self, alpha: float = 0.3):
        self.alpha = alpha
        self.scores: dict[str, float] = {}

    def update(self, memory_key: str, reward: float) -> float:
        self.scores[memory_key] = self.scores.get(memory_key, 0.5) + self.alpha * reward
        return max(0.0, min(1.0, self.scores[memory_key]))

    def rank(self, memories: list[dict]) -> list[dict]:
        return sorted(memories,
                      key=lambda m: -self.scores.get(str(m.get("key") or m.get("id") or ""), 0.5))

    def run(self, memories: list[dict], reward: float = 0.0,
            memory_key: str = "", **kw: Any) -> PatternResult:
        if memory_key:
            self.update(memory_key, reward)
        return PatternResult(success=True,
                             output=self.rank(memories),
                             metadata={"score": self.scores.get(memory_key)})


class MemorySynthesizer:
    """P2-113 Memory Synthesis from Execution Logs — distill logs into facts."""

    name = "memory_synthesis"

    def __init__(self, model: ModelProvider):
        self.model = model

    def run(self, logs: list[dict] | str, **kw: Any) -> PatternResult:
        text = json.dumps(logs, ensure_ascii=False, default=str)[:12000] if not isinstance(logs, str) else logs[:12000]
        try:
            out = call_text(self.model,
                            "Extract durable facts/preferences/lessons from these execution logs. "
                            "Output JSON list: [{\"key\":\"...\",\"content\":\"...\",\"kind\":\"fact|lesson|pref\"}].",
                            text)
            return PatternResult(success=True, output=out)
        except Exception as exc:
            return PatternResult(success=False, error=str(exc))


class EpisodicMemory:
    """P2-71 Episodic Memory Retrieval/Injection — recall past episodes by similarity."""

    name = "episodic_memory"

    def __init__(self, workspace: str | Path, limit: int = 50):
        self.path = Path(workspace) / ".episodic.jsonl"
        self.limit = limit

    def record(self, episode: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), **episode},
                                ensure_ascii=False, default=str) + "\n")

    def recall(self, query: str, k: int = 5) -> list[dict]:
        if not self.path.exists():
            return []
        q = set(query.lower().split())
        scored = []
        for line in self.path.read_text(encoding="utf-8").splitlines()[-self.limit * 5:]:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            text = json.dumps(e, ensure_ascii=False).lower()
            score = len(q & set(text.split()))
            if score:
                scored.append((score, e))
        scored.sort(key=lambda x: -x[0])
        return [e for _, e in scored[:k]]

    def section(self, query: str, max_chars: int = 3000) -> str:
        eps = self.recall(query, 5)
        return json.dumps(eps, ensure_ascii=False, default=str)[:max_chars]

    def run(self, query: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.recall(query, int(kw.get("k", 5))))


class WorkingMemoryTracker:
    """P2-193 Working Memory via Task Tracking — structured todo/goal state."""

    name = "working_memory"

    def __init__(self):
        self.goals: list[dict[str, Any]] = []
        self.facts: dict[str, Any] = {}

    def set_goal(self, goal: str, status: str = "active") -> int:
        self.goals.append({"goal": goal, "status": status, "ts": now_ms()})
        return len(self.goals) - 1

    def update_goal(self, idx: int, status: str) -> None:
        if 0 <= idx < len(self.goals):
            self.goals[idx]["status"] = status
            self.goals[idx]["updated"] = now_ms()

    def remember(self, key: str, value: Any) -> None:
        self.facts[key] = value

    def snapshot(self) -> dict[str, Any]:
        return {"goals": self.goals[-20:], "facts": dict(self.facts)}

    def run(self, op: str = "snapshot", **kw: Any) -> PatternResult:
        if op == "set_goal":
            return PatternResult(success=True, output=self.set_goal(str(kw.get("goal", ""))))
        if op == "update_goal":
            self.update_goal(int(kw.get("idx", 0)), str(kw.get("status", "done")))
        if op == "remember":
            self.remember(str(kw.get("key", "")), kw.get("value"))
        return PatternResult(success=True, output=self.snapshot())


class TenantMemoryIsolator:
    """P2-119 Multi-Tenant Agent Memory Isolation — namespaced stores per tenant."""

    name = "tenant_memory_isolation"

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _dir(self, tenant: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in tenant)
        d = self.root / safe
        d.mkdir(parents=True, exist_ok=True)
        return d

    def write(self, tenant: str, key: str, value: Any) -> None:
        (self._dir(tenant) / f"{key}.json").write_text(
            json.dumps(value, ensure_ascii=False, default=str), encoding="utf-8")

    def read(self, tenant: str, key: str) -> Any:
        p = self._dir(tenant) / f"{key}.json"
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def run(self, tenant: str = "default", op: str = "read", **kw: Any) -> PatternResult:
        if op == "write":
            self.write(tenant, str(kw.get("key", "k")), kw.get("value"))
            return PatternResult(success=True)
        return PatternResult(success=True,
                             output=self.read(tenant, str(kw.get("key", "k"))))


class CrossAgentLessonSharing:
    """P2-46 Cross-Agent Lesson Sharing via Git — lessons committed & pulled."""

    name = "cross_agent_lessons"

    def __init__(self, lessons_dir: str | Path):
        self.dir = Path(lessons_dir)
        self.dir.mkdir(parents=True, exist_ok=True)

    def share(self, lesson: dict[str, Any]) -> str:
        lid = f"lesson_{uuid.uuid4().hex[:8]}"
        (self.dir / f"{lid}.json").write_text(
            json.dumps(lesson, ensure_ascii=False, indent=2), encoding="utf-8")
        return lid

    def pull(self, since_ts: float = 0.0) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if float(d.get("ts", 0)) >= since_ts:
                    out.append(d)
            except Exception:
                continue
        return out

    def run(self, op: str = "pull", lesson: dict | None = None, **kw: Any) -> PatternResult:
        if op == "share" and lesson:
            return PatternResult(success=True, output=self.share(lesson))
        return PatternResult(success=True, output=self.pull(float(kw.get("since", 0))))


class PersistentTestMemory:
    """P2-130 Persistent Test Memory Feedback — remember test outcomes per change."""

    name = "test_memory"

    def __init__(self, workspace: str | Path):
        self.path = Path(workspace) / ".test_memory.jsonl"

    def record(self, change: str, passed: bool, detail: str = "") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), "change": change,
                                 "passed": passed, "detail": detail[:500]},
                                ensure_ascii=False) + "\n")

    def regressions(self, change: str) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if change in str(e.get("change", "")) and not e.get("passed"):
                out.append(e)
        return out

    def run(self, op: str = "regressions", **kw: Any) -> PatternResult:
        if op == "record":
            self.record(str(kw.get("change", "")), bool(kw.get("passed")),
                        str(kw.get("detail", "")))
            return PatternResult(success=True)
        return PatternResult(success=True,
                             output=self.regressions(str(kw.get("change", ""))))


class SelfIdentity:
    """P2-156 Self-Identity Accumulation — persistent agent persona/state file."""

    name = "self_identity"

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"traits": {}, "history": []}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {"traits": {}, "history": []}

    def observe(self, trait: str, value: Any) -> None:
        d = self.load()
        d.setdefault("traits", {})[trait] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    def remember_episode(self, text: str) -> None:
        d = self.load()
        d.setdefault("history", []).append({"ts": time.time(), "text": text[:500]})
        d["history"] = d["history"][-100:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    def prompt_section(self, max_chars: int = 2000) -> str:
        d = self.load()
        return json.dumps(d, ensure_ascii=False)[:max_chars]

    def run(self, op: str = "load", **kw: Any) -> PatternResult:
        if op == "observe":
            self.observe(str(kw.get("trait", "")), kw.get("value"))
        elif op == "episode":
            self.remember_episode(str(kw.get("text", "")))
        return PatternResult(success=True, output=self.load())
