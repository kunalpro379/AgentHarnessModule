from __future__ import annotations

import re
from typing import Callable, Sequence, TypeVar

from Agents.ContextMgmt.Budgeter import Block
from Agents.ContextMgmt.Tokens import count_tokens, truncate_to_tokens
from Agents.Memory.Semantic.Extraction import RuleFactExtractor
from Agents.Prompts import load_prompt

T = TypeVar("T")

SIGNAL_RE = re.compile(r"(error|exception|fail|failed|assert|traceback|warning|exit code [1-9])", re.I)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def extract_lines(text: str, max_tokens: int, pattern: re.Pattern[str] = SIGNAL_RE,
                  context: int = 1, counter: Callable[[str], int] = count_tokens) -> str:
    lines = text.splitlines()
    keep = set()
    for i, line in enumerate(lines):
        if pattern.search(line):
            keep.update(range(max(0, i - context), min(len(lines), i + context + 1)))
    if not keep:
        return truncate_to_tokens(text, max_tokens, counter, keep="both")
    out, prev = [], -1
    for i in sorted(keep):
        if i != prev + 1:
            out.append(f"[... {i - prev - 1} lines ...]")
        out.append(lines[i])
        prev = i
    if prev < len(lines) - 1:
        out.append(f"[... {len(lines) - 1 - prev} lines ...]")
    joined = "\n".join(out)
    if context > 0 and counter(joined) > max_tokens:
        return extract_lines(text, max_tokens, pattern, 0, counter)
    return truncate_to_tokens(joined, max_tokens, counter, keep="both")


def extractive_summary(turns: Sequence[str], max_tokens: int,
                       counter: Callable[[str], int] = count_tokens) -> str:
    extract = RuleFactExtractor()
    facts: dict[tuple[str, str], str] = {}
    other: list[str] = []
    for turn in turns:
        claims = extract(turn, t=0.0)
        for c in claims:
            if c.kind == "delete":
                facts.pop((c.subject, c.attribute), None)
            elif c.scope != "session" and c.confidence >= 0.5:
                facts[(c.subject, c.attribute)] = f"{c.subject} {c.attribute}: {c.value}"
        if not claims and turn.strip():
            other.append(_SENTENCE_RE.split(turn.strip())[0])
    lines = [f"- {f}" for f in facts.values()] + [f"- {o}" for o in other]
    out, used = [], 0
    for line in lines:
        cost = counter(line) + 1
        if used + cost > max_tokens:
            break
        out.append(line)
        used += cost
    return "\n".join(out)


def model_summary(turns: Sequence[str], max_tokens: int,
                  complete: Callable[[str], str],
                  counter: Callable[[str], int] = count_tokens) -> str:
    prompt = load_prompt("SummarizeHistory.md").format(
        max_words=max(10, int(max_tokens * 0.7)), text="\n".join(turns))
    raw = complete(prompt)
    return truncate_to_tokens(raw.strip(), max_tokens, counter)


def compact_history(events: list[Block], keep_recent: int, max_summary_tokens: int,
                    summarize: Callable[[Sequence[str], int], str] = extractive_summary) -> list[Block]:
    events = sorted(events, key=lambda b: b.order)
    split = max(0, len(events) - keep_recent)
    old, recent = events[:split], events[split:]
    if not old:
        return recent
    summary = summarize([b.text for b in old], max_summary_tokens)
    head = Block("events", f"(summary of {len(old)} earlier events)\n{summary}",
                 value=max(b.value for b in old), order=old[0].order, id="summary")
    return [head] + recent


def edge_order(items: Sequence[T], key: Callable[[T], float]) -> list[T]:
    ranked = sorted(items, key=key, reverse=True)
    front, back = ranked[0::2], ranked[1::2]
    return front + back[::-1]
