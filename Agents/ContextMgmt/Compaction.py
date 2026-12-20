from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from Agents.Types.Messages import Message

SUMMARY_HEADER = "[Summary of earlier turns, compacted by the harness]"

Summarizer = Callable[[list[Message]], str]


def _short_args(arguments: dict) -> str:
    import json
    s = json.dumps(arguments, ensure_ascii=False, default=str)
    return s if len(s) <= 60 else s[:57] + "..."


def _is_failure(content: str) -> bool:
    head = content.strip().splitlines()[0] if content.strip() else ""
    return head.startswith(("Error:", "Permission denied", "TIMED OUT")) or "FAILED" in head or "failed" in head[:40]


def _split_summary(content: str) -> tuple[list[str], list[str], list[str]]:
    lines = content.splitlines()
    body = [l for l in lines[1:] if l and not l.startswith(("Files edited", "Important failures", "  "))]
    touched: list[str] = []
    failures: list[str] = []
    for l in lines:
        if l.startswith("Files edited so far:"):
            touched = [p.strip() for p in l.split(":", 1)[1].split(",") if p.strip()]
        if l.startswith("Important failures"):
            idx = lines.index(l)
            failures = [x.strip() for x in lines[idx + 1:] if x.strip()]
    return body, touched, failures


def extractive_summary(messages: list[Message], max_failure_lines: int = 24) -> str:
    results = {m.tool_call_id: m for m in messages if m.role == "tool"}
    lines: list[str] = []
    touched: list[str] = []
    failures: list[str] = []
    for m in messages:
        if m.role == "user" and m.content.startswith(SUMMARY_HEADER):
            old_lines, old_touched, old_failures = _split_summary(m.content)
            lines += old_lines
            touched += old_touched
            failures += old_failures
        elif m.role == "user" and m.content:
            lines.append(f"- user: {m.content.splitlines()[0][:100]}")
        for c in m.tool_calls:
            r = results.get(c.id)
            head = r.content.strip().splitlines()[0][:100] if r and r.content.strip() else "(no result)"
            lines.append(f"- {c.name}({_short_args(c.arguments)}) -> {head}")
            if c.name in ("edit_file", "write_file", "apply_patch") and "path" in c.arguments:
                touched.append(str(c.arguments["path"]))
            if r is not None and _is_failure(r.content):
                failures += r.content.strip().splitlines()[:6]
    out = [SUMMARY_HEADER] + lines
    if touched:
        out.append("Files edited so far: " + ", ".join(dict.fromkeys(touched)))
    if failures:
        out.append("Important failures (verbatim):")
        out += [f"  {line}" for line in failures[-max_failure_lines:]]
    return "\n".join(out)


@dataclass
class CompactionPlan:
    summary: str
    cut: int
    dropped: int


def plan_compaction(messages: list[Message], keep_recent_turns: int,
                    summarizer: Summarizer = extractive_summary) -> CompactionPlan | None:
    if len(messages) <= keep_recent_turns + 1:
        return None
    for cut in range(1, len(messages) - keep_recent_turns):
        if messages[cut].role == "user" and messages[cut].tool_call_id == "":
            if cut > 0 and messages[cut - 1].role == "assistant" and messages[cut - 1].tool_calls:
                continue
            dropped = messages[:cut]
            kept = messages[cut:]
            if any(m.role == "tool" for m in kept[:1]) :
                continue
            if any(m.role == "assistant" and m.tool_calls for m in dropped[-1:]):
                results = {m.tool_call_id for m in kept if m.role == "tool"}
                missing = [c.id for c in dropped[-1].tool_calls if c.id not in results]
                if missing:
                    continue
            return CompactionPlan(summarizer(dropped), cut, len(dropped))
    return None
