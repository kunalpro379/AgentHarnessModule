"""Persistent LLM token-usage ledger.

Every Harness run appends one JSONL record to
``<state_dir>/usage/usage.jsonl`` so the dashboard can show real token
consumption, per-model breakdowns and cost estimates — across CLI runs,
webserver chats, built agents and automation nodes.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from Agents.Paths import state_dir

# USD per 1M tokens: (prompt, completion). Unknown/local models -> 0.
_PRICES: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-5": (1.25, 10.00),
    "o1": (15.00, 60.00),
    "o3": (10.00, 40.00),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
    "llama-3.3-70b": (0.50, 0.50),
    "mistral-large": (2.00, 6.00),
    "deepseek-chat": (0.27, 1.10),
    "qwen2.5-72b": (0.40, 0.40),
}


def _norm(model: str) -> str:
    return (model or "").strip().lower().split("/")[-1].split(":")[0]


def price_for(model: str) -> tuple[float, float] | None:
    key = _norm(model)
    if not key:
        return None
    for known, price in _PRICES.items():
        if key == known or key.startswith(known):
            return price
    return None


def _ledger_path(workspace: str | Path) -> Path:
    return state_dir(workspace) / "usage" / "usage.jsonl"


def record_run(workspace: str | Path, *, model: str = "",
               prompt_tokens: int = 0, completion_tokens: int = 0,
               turns: int = 0, steps: int = 0, status: str = "",
               duration_s: float = 0.0, task: str = "",
               kind: str = "") -> None:
    """Append one run record. Never raises — telemetry must not break runs."""
    try:
        path = _ledger_path(workspace)
        path.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": round(time.time(), 3),
            "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "model": model or "unknown",
            "kind": kind or "run",
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "turns": int(turns or 0),
            "steps": int(steps or 0),
            "status": status or "",
            "duration_s": round(float(duration_s or 0.0), 3),
            "task": (task or "")[:160],
        }
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _read_all(workspace: str | Path) -> list[dict]:
    path = _ledger_path(workspace)
    out: list[dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        pass
    return out


def usage_summary(workspace: str | Path, days: int = 30) -> dict[str, Any]:
    """Aggregate ledger into totals, per-model and per-day breakdowns."""
    cutoff = time.time() - days * 86400
    rows = [r for r in _read_all(workspace)
            if float(r.get("ts") or 0) >= cutoff]

    totals = {"runs": 0, "prompt_tokens": 0, "completion_tokens": 0,
              "total_tokens": 0, "duration_s": 0.0, "turns": 0, "steps": 0}
    per_model: dict[str, dict] = {}
    per_day: dict[str, dict] = {}
    est_cost = 0.0
    priced_models = 0

    for r in rows:
        p = int(r.get("prompt_tokens") or 0)
        c = int(r.get("completion_tokens") or 0)
        model = str(r.get("model") or "unknown")
        day = str(r.get("iso") or "")[:10] or time.strftime(
            "%Y-%m-%d", time.localtime(float(r.get("ts") or 0)))

        totals["runs"] += 1
        totals["prompt_tokens"] += p
        totals["completion_tokens"] += c
        totals["total_tokens"] += p + c
        totals["duration_s"] += float(r.get("duration_s") or 0.0)
        totals["turns"] += int(r.get("turns") or 0)
        totals["steps"] += int(r.get("steps") or 0)

        m = per_model.setdefault(model, {
            "model": model, "runs": 0, "prompt_tokens": 0,
            "completion_tokens": 0, "total_tokens": 0,
            "duration_s": 0.0, "cost_usd": 0.0, "priced": False,
        })
        m["runs"] += 1
        m["prompt_tokens"] += p
        m["completion_tokens"] += c
        m["total_tokens"] += p + c
        m["duration_s"] += float(r.get("duration_s") or 0.0)

        price = price_for(model)
        if price:
            m["priced"] = True
            priced_models += 1
            cost = (p * price[0] + c * price[1]) / 1_000_000
            m["cost_usd"] += cost
            est_cost += cost

        d = per_day.setdefault(day, {"date": day, "runs": 0,
                                     "prompt_tokens": 0,
                                     "completion_tokens": 0})
        d["runs"] += 1
        d["prompt_tokens"] += p
        d["completion_tokens"] += c

    models = sorted(per_model.values(), key=lambda m: -m["total_tokens"])
    days_list = [per_day[k] for k in sorted(per_day)]
    for d in days_list:
        d["total_tokens"] = d["prompt_tokens"] + d["completion_tokens"]

    return {
        "success": True,
        "window_days": days,
        "totals": totals,
        "estimated_cost_usd": round(est_cost, 6),
        "pricing": "known" if priced_models else ("partial" if models else "none"),
        "per_model": models,
        "per_day": days_list,
        "recent": rows[-25:][::-1],
    }
