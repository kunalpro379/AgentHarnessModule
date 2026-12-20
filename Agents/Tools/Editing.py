from __future__ import annotations

import difflib
import re
from dataclasses import dataclass


class EditError(Exception):
    pass


@dataclass
class Applied:
    text: str
    strategy: str
    edits: int


LEVEL_NAMES = ["exact", "ignore-trailing-space", "ignore-indent"]


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip())]


def _norm(line: str, level: int) -> str:
    if level == 0:
        return line
    if level == 1:
        return line.rstrip()
    return line.strip()


def find_block(lines: list[str], block: list[str], level: int) -> list[int]:
    n = len(block)
    hits = []
    for i in range(0, len(lines) - n + 1):
        if all(_norm(lines[i + j], level) == _norm(block[j], level) for j in range(n)):
            hits.append(i)
    return hits


def _splice(lines: list[str], start: int, count: int, block: list[str]) -> list[str]:
    return lines[:start] + block + lines[start + count:]


def _join(lines: list[str], trailing_newline: bool) -> str:
    text = "\n".join(lines)
    return text + "\n" if trailing_newline and text else text


def reindent(new: list[str], old_block: list[str], matched: list[str]) -> list[str]:
    src = next((_indent(x) for x in old_block if x.strip()), "")
    dst = next((_indent(x) for x in matched if x.strip()), "")
    if src == dst:
        return new
    out = []
    for line in new:
        if not line.strip():
            out.append("")
        elif line.startswith(src):
            out.append(dst + line[len(src):])
        else:
            width = len(_indent(line)) + len(dst) - len(src)
            if width < 0:
                raise EditError(f"cannot shift this line left by {len(src) - len(dst)} columns: {line!r}")
            out.append(dst[:width] + line.lstrip())
    return out


def closest_region(lines: list[str], block: list[str], context: int = 3) -> str:
    if not block:
        return ""
    target = block[0].strip()
    best_i, best_score = 0, -1
    probe = target[:40]
    for i, line in enumerate(lines):
        score = 0
        if probe and probe in line:
            score = 10
        score += sum(1 for w in re.findall(r"\w+", target.lower())
                     if w in line.lower())
        if score > best_score:
            best_score, best_i = score, i
    lo = max(0, best_i - context)
    hi = min(len(lines), best_i + context + 1)
    return "\n".join(f"{i + 1}: {lines[i]}" for i in range(lo, hi))


def apply_search_replace(text: str, search: str, replace: str,
                         replace_all: bool = False) -> Applied:
    lines = text.splitlines()
    old, new = search.splitlines(), replace.splitlines()
    if not old:
        raise EditError("search text is empty; quote the lines you want to replace")
    for level in range(3):
        hits = find_block(lines, old, level)
        if not hits:
            continue
        if len(hits) > 1 and not replace_all:
            where = ", ".join(str(h + 1) for h in hits)
            raise EditError(f"search text matches {len(hits)} places (lines {where}); "
                            "add surrounding lines to make it unique, or set replace_all")
        for i in reversed(hits):
            block = new if level < 2 else reindent(new, old, lines[i:i + len(old)])
            lines = _splice(lines, i, len(old), block)
        return Applied(_join(lines, text.endswith("\n")), LEVEL_NAMES[level], len(hits))
    raise EditError("search text not found in file.\n" + closest_region(lines, old))


@dataclass
class Hunk:
    old_start: int
    old: list[str]
    new: list[str]


_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_unified_diff(diff: str) -> list[Hunk]:
    hunks: list[Hunk] = []
    current: Hunk | None = None
    old_buf: list[str] = []
    new_buf: list[str] = []
    for line in diff.splitlines():
        m = _HUNK_RE.match(line)
        if m:
            if current is not None:
                current.old = old_buf
                current.new = new_buf
                hunks.append(current)
            current = Hunk(int(m.group(1)), [], [])
            old_buf, new_buf = [], []
            continue
        if current is None:
            continue
        if line.startswith("-") and not line.startswith("---"):
            old_buf.append(line[1:])
        elif line.startswith("+") and not line.startswith("+++"):
            new_buf.append(line[1:])
        elif line.startswith(" "):
            old_buf.append(line[1:])
            new_buf.append(line[1:])
        elif line.startswith("\\"):
            continue
    if current is not None:
        current.old = old_buf
        current.new = new_buf
        hunks.append(current)
    if not hunks:
        raise EditError("no hunks found; expected @@ -start,count +start,count @@ headers")
    return hunks


def apply_hunks(text: str, hunks: list[Hunk], strict: bool = False) -> Applied:
    lines = text.splitlines()
    offset = 0
    used: list[str] = []
    for k, h in enumerate(hunks, 1):
        hint = h.old_start - 1 + offset
        if not h.old:
            at = max(0, min(h.old_start + offset, len(lines)))
            lines = _splice(lines, at, 0, h.new)
            offset += len(h.new)
            continue
        if strict:
            if lines[hint:hint + len(h.old)] != h.old:
                raise EditError(f"hunk {k} does not match at line {h.old_start} (strict mode).\n"
                                + closest_region(lines, h.old))
            at, level = hint, 0
        else:
            at = level = None
            for lvl in range(3):
                hits = find_block(lines, h.old, lvl)
                if hits:
                    at, level = min(hits, key=lambda s: abs(s - hint)), lvl
                    break
            if at is None:
                raise EditError(f"hunk {k} context not found in file.\n" + closest_region(lines, h.old))
        block = h.new if level < 2 else reindent(h.new, h.old, lines[at:at + len(h.old)])
        lines = _splice(lines, at, len(h.old), block)
        offset += len(h.new) - len(h.old) + (at - hint)
        used.append(LEVEL_NAMES[level] if at == hint else f"{LEVEL_NAMES[level]}, moved {at - hint:+d} lines")
    strategy = "; ".join(dict.fromkeys(used)) or "insert"
    return Applied(_join(lines, text.endswith("\n") or not text), strategy, len(hunks))


def unified_diff(old: str, new: str, path: str = "file") -> str:
    return "".join(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True),
        fromfile=f"a/{path}", tofile=f"b/{path}"))
