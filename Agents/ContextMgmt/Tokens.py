from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Callable, Literal

_PIECES = re.compile(r"\w+|[^\w\s]")


@lru_cache(maxsize=65536)
def count_tokens(text: str) -> int:
    return sum(1 + len(p) // 8 for p in _PIECES.findall(text))


def count_message_tokens(messages: list[dict]) -> int:
    return count_tokens(json.dumps(messages, ensure_ascii=False, default=str))


class HFTokenCounter:
    def __init__(self, name: str = "HuggingFaceTB/SmolLM2-135M-Instruct") -> None:
        from transformers import AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(name)

    def __call__(self, text: str) -> int:
        return len(self.tokenizer(text, add_special_tokens=False)["input_ids"])


def truncate_to_tokens(text: str, max_tokens: int, counter: Callable[[str], int] = count_tokens,
                       keep: Literal["head", "tail", "both"] = "head") -> str:
    if counter(text) <= max_tokens:
        return text
    if max_tokens <= 0:
        return ""
    lines = text.splitlines()
    if keep == "both":
        marker_budget = 12
        half = max(1, (max_tokens - marker_budget) // 2)
        head = _take_lines(lines, half, counter)
        tail = _take_lines(lines[::-1], half, counter)[::-1]
        if not head and not tail:
            return _cut_words(text, max_tokens, counter, "head")
        omitted = len(lines) - len(head) - len(tail)
        return "\n".join(head + [f"[... {omitted} lines omitted ...]"] + tail)
    if keep == "tail":
        kept = _take_lines(lines[::-1], max_tokens, counter)[::-1]
    else:
        kept = _take_lines(lines, max_tokens, counter)
    if kept:
        return "\n".join(kept)
    return _cut_words(text, max_tokens, counter, keep)


def _cut_words(text: str, max_tokens: int, counter: Callable[[str], int], keep: str) -> str:
    words = text.split()
    if keep == "tail":
        words = words[::-1]
    out: list[str] = []
    for word in words:
        if counter(" ".join(out + [word])) > max_tokens:
            break
        out.append(word)
    return " ".join(out[::-1] if keep == "tail" else out)


def _take_lines(lines: list[str], max_tokens: int, counter: Callable[[str], int]) -> list[str]:
    out: list[str] = []
    used = 0
    for line in lines:
        cost = counter(line) + 1
        if used + cost > max_tokens:
            break
        out.append(line)
        used += cost
    return out
