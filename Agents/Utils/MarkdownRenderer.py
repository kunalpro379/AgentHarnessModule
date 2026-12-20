"""Lightweight terminal Markdown renderer using gray, white, orange, and green."""
from __future__ import annotations

import re
import textwrap

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_CODE_SPAN_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^\*]+?)\*(?!\*)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_ORDERED_RE = re.compile(r"^(\s*)(\d+)\.\s+(.*)$")
_UNORDERED_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")

_ORANGE = "\x1b[38;2;255;153;51m"
_BOLD_ORANGE = "\x1b[1;38;2;255;153;51m"
_GREEN = "\x1b[38;2;74;222;128m"
_WHITE = "\x1b[38;2;248;250;252m"
_BOLD_WHITE = "\x1b[1;38;2;248;250;252m"
_GRAY = "\x1b[38;2;148;163;184m"
_DIM_GRAY = "\x1b[38;2;100;116;139m"
_RESET = "\x1b[0m"


def visible_len(text: str) -> int:
    """Return display length excluding ANSI escape sequences."""
    return len(_ANSI_RE.sub("", text))


def pad_ansi(text: str, width: int) -> str:
    """Right-pad text containing ANSI codes to a fixed visible column width."""
    pad = max(0, width - visible_len(text))
    return text + (" " * pad)


def _format_inline(text: str, color: bool = True) -> str:
    if not color:
        text = _LINK_RE.sub(r"\1 (\2)", text)
        return _BOLD_RE.sub(lambda m: m.group(1) or m.group(2), text)

    tokens: list[str] = []

    def _stash(styled: str) -> str:
        idx = len(tokens)
        tokens.append(styled)
        return f"\x00T{idx}\x00"

    text = _CODE_SPAN_RE.sub(lambda m: _stash(f"{_ORANGE}{m.group(1)}{_RESET}"), text)
    text = _LINK_RE.sub(
        lambda m: _stash(f"\x1b[4m{_WHITE}{m.group(1)}{_RESET} {_DIM_GRAY}({m.group(2)}){_RESET}"),
        text,
    )
    text = _BOLD_RE.sub(lambda m: f"{_BOLD_WHITE}{m.group(1) or m.group(2)}{_RESET}", text)
    text = _ITALIC_RE.sub(lambda m: f"{_GRAY}{m.group(1)}{_RESET}", text)
    for idx, val in enumerate(tokens):
        text = text.replace(f"\x00T{idx}\x00", val)
    return text


def wrap_ansi(text: str, width: int, subsequent_indent: str = "") -> list[str]:
    """Wrap text preserving ANSI color codes cleanly across line breaks."""
    plain = _ANSI_RE.sub("", text)
    if len(plain) <= width:
        return [text]

    # Word-wrap on plain words while re-applying active SGR codes on wrapped lines
    words = text.split(" ")
    lines: list[str] = []
    cur: list[str] = []
    cur_len = 0
    active_sgr = ""
    sub_len = visible_len(subsequent_indent)

    for word in words:
        wlen = visible_len(word)
        extra = 1 if cur else 0
        limit = width if not lines else max(10, width - sub_len)
        if cur and cur_len + extra + wlen > limit:
            lines.append(("" if not lines else subsequent_indent) + " ".join(cur) + _RESET)
            cur = [active_sgr + word] if active_sgr else [word]
            cur_len = wlen
        else:
            cur.append(word)
            cur_len += extra + wlen
        for match in _ANSI_RE.finditer(word):
            code = match.group(0)
            active_sgr = "" if code == _RESET else code

    if cur:
        prefix = "" if not lines else subsequent_indent
        lines.append(prefix + " ".join(cur) + (_RESET if active_sgr else ""))
    return lines or [""]


def render_markdown(text: str, width: int = 74, color: bool = True) -> list[str]:
    """Convert Markdown text into terminal-formatted lines within `width` columns."""
    raw_lines = str(text or "").splitlines()
    out: list[str] = []
    in_code = False
    code_lang = ""

    for raw in raw_lines:
        stripped = raw.strip()

        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_lang = stripped[3:].strip() or "code"
                bar = "─" * max(4, min(width - 4 - len(code_lang), 36))
                hdr = f"┌─ {code_lang} {bar}"
                out.append(f"{_DIM_GRAY}{hdr}{_RESET}" if color else hdr)
            else:
                in_code = False
                end_bar = "└" + "─" * min(40, width - 2)
                out.append(f"{_DIM_GRAY}{end_bar}{_RESET}" if color else end_bar)
            continue

        if in_code:
            for chunk in textwrap.wrap(raw, max(12, width - 4), drop_whitespace=False) or [""]:
                out.append(f"{_DIM_GRAY}│{_RESET} {_WHITE}{chunk}{_RESET}" if color else f"| {chunk}")
            continue

        if not stripped:
            out.append("")
            continue

        if stripped in ("---", "***", "___"):
            rule = "─" * min(width, 52)
            out.append(f"{_DIM_GRAY}{rule}{_RESET}" if color else rule)
            continue

        h_match = _HEADING_RE.match(stripped)
        if h_match:
            lvl = len(h_match.group(1))
            title = h_match.group(2).strip()
            styled = f"{_BOLD_ORANGE if lvl <= 2 else _BOLD_WHITE}{title}{_RESET}" if color else title.upper()
            out.extend(wrap_ansi(styled, width))
            continue

        if stripped.startswith(">"):
            body = _format_inline(stripped.lstrip("> ").strip(), color)
            prefix = f"{_DIM_GRAY}│ {_RESET}" if color else "> "
            for wrapped in wrap_ansi(f"{prefix}{_GRAY if color else ''}{body}{_RESET if color else ''}", width, prefix):
                out.append(wrapped)
            continue

        if "|" in stripped and stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "---") for c in cells):
                sep = "─" * min(width, 48)
                out.append(f"{_DIM_GRAY}{sep}{_RESET}" if color else sep)
            else:
                joined = ("  │  " if not color else f"  {_DIM_GRAY}│{_RESET}  ").join(
                    _format_inline(c, color) for c in cells
                )
                out.extend(wrap_ansi(joined, width))
            continue

        u_match = _UNORDERED_RE.match(raw)
        if u_match:
            indent_spaces = "  " * (len(u_match.group(1)) // 2)
            bullet = f"{_GREEN}•{_RESET}" if color else "*"
            body = _format_inline(u_match.group(2).strip(), color)
            prefix = f"{indent_spaces}{bullet} "
            out.extend(wrap_ansi(f"{prefix}{body}", width, indent_spaces + "  "))
            continue

        o_match = _ORDERED_RE.match(raw)
        if o_match:
            indent_spaces = "  " * (len(o_match.group(1)) // 2)
            num = f"{_ORANGE}{o_match.group(2)}.{_RESET}" if color else f"{o_match.group(2)}."
            body = _format_inline(o_match.group(3).strip(), color)
            prefix = f"{indent_spaces}{num} "
            out.extend(wrap_ansi(f"{prefix}{body}", width, indent_spaces + "   "))
            continue

        out.extend(wrap_ansi(_format_inline(raw, color), width))

    if in_code:
        out.append((f"{_DIM_GRAY}└" + "─" * min(40, width - 2) + _RESET) if color else "+---")
    return out or [""]
