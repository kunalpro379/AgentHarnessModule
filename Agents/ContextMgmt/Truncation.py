from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

ERROR_PATTERNS = re.compile(
    r"(error|exception|traceback|failed|failure|assert|fatal|panic|denied|refused|"
    r"not found|no such|cannot|can't|invalid|unexpected|missing|timed? ?out|"
    r"E\s{2,}|FAILED|ERROR\b)",
    re.IGNORECASE,
)

_CAPTURE_MARKER = re.compile(r"\[\.\.\. \[(\d+) bytes not captured\] \.\.\.\]")


@dataclass
class Truncated:
    text: str
    total_lines: int
    kept_lines: int
    rescued_lines: int
    truncated: bool


def capture_dropped_bytes(text: str) -> int:
    m = _CAPTURE_MARKER.search(text)
    return int(m.group(1)) if m else 0


def truncate_output(text: str, max_lines: int = 120, max_line_chars: int = 400,
                    head: int = 30, tail: int = 50, max_rescued: int = 30,
                    spill_path: Path | None = None, spill_name: str | None = None) -> Truncated:
    lines = [ln if len(ln) <= max_line_chars else ln[:max_line_chars] + f" ...[{len(ln) - max_line_chars} chars]"
             for ln in text.splitlines()]
    n = len(lines)
    if n <= max_lines:
        return Truncated("\n".join(lines), n, n, 0, truncated=False)

    head, tail = min(head, max_lines // 3), min(tail, max_lines // 2)
    keep = set(range(head)) | set(range(n - tail, n))
    rescued = 0
    budget = min(max_rescued, max_lines - len(keep))
    for i in range(head, n - tail):
        if rescued >= budget:
            break
        if ERROR_PATTERNS.search(lines[i]):
            for j in (i - 1, i, i + 1):
                if head <= j < n - tail and j not in keep and rescued < budget:
                    keep.add(j)
                    rescued += 1

    out: list[str] = []
    prev = -1
    for i in sorted(keep):
        if i != prev + 1:
            out.append(f"... [{i - prev - 1} lines omitted] ...")
        out.append(lines[i])
        prev = i
    dropped = capture_dropped_bytes(text)
    lost = f"; {dropped} bytes were dropped from the middle during capture and are lost" if dropped else ""
    if spill_path is not None:
        spill_path.parent.mkdir(parents=True, exist_ok=True)
        spill_path.write_text(f"[incomplete: {dropped} bytes were dropped during capture]\n{text}" if dropped else text)
        count = "kept" if dropped else "total"
        saved = "kept" if dropped else "full"
        name = spill_name or spill_path.name
        out.append(f"[output truncated: {n} lines {count}{lost}; {saved} text saved to {name}, "
                   f"read it with read_file if you need more]")
    else:
        out.append(f"[output truncated: showing {len(keep)} of {n} lines{lost}]")
    return Truncated("\n".join(out), n, len(keep), rescued, truncated=True)
