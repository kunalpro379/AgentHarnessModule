from __future__ import annotations

import re
import time
from collections import Counter
from pathlib import Path

from Agents.ContextMgmt.Tokens import count_tokens
from .RepoSearch import SymbolIndex

_INDEX_CACHE: dict[str, tuple[float, SymbolIndex]] = {}
_CACHE_TTL_S = 30.0


def rank_files(idx: SymbolIndex, focus: str = "") -> list[tuple[str, float]]:
    words = set(re.findall(r"\w+", focus.lower()))
    ref_counts: Counter[str] = Counter()
    for fs in idx.files.values():
        for used in fs.names_used:
            ref_counts[used] += 1
    scores: dict[str, float] = {}
    for path, fs in idx.files.items():
        defined = {s.name.split(".")[-1] for s in fs.symbols}
        refs = sum(max(0, ref_counts[n] - (1 if n in fs.names_used else 0)) for n in defined)
        stem_hits = sum(w in words for w in re.findall(r"\w+", Path(path).stem.lower()))
        named = sum(n.lower() in words for n in defined)
        scores[path] = refs + 5 * (named + stem_hits)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def render_file(fs) -> str:
    lines = [fs.path]
    symbols = sorted(fs.symbols, key=lambda s: s.line)
    for i, s in enumerate(symbols):
        branch = " └ " if i == len(symbols) - 1 else " ├ "
        lines.append(f" {branch}{s.signature}")
    if not symbols:
        lines.append(" (no symbols)")
    return "\n".join(lines)


def _cached_index(root: Path) -> SymbolIndex:
    key = str(root.resolve())
    now = time.monotonic()
    cached = _INDEX_CACHE.get(key)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_S:
        return cached[1]
    idx = SymbolIndex(root)
    _INDEX_CACHE[key] = (now, idx)
    return idx


def build_repo_map(root: Path, max_tokens: int = 1024, focus: str = "") -> str:
    idx = _cached_index(root)
    blocks, used, skipped = [], 0, 0
    for path, _ in rank_files(idx, focus):
        block = render_file(idx.files[path])
        cost = count_tokens(block)
        if used + cost > max_tokens:
            skipped += 1
            continue
        blocks.append(block)
        used += cost
    if skipped:
        blocks.append(f"[{skipped} more files not shown; use find_files or search]")
    return "\n".join(blocks)
