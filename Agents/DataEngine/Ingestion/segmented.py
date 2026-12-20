"""Segmented record files: one record per line, a short segment code first, fields separated by a delimiter.

Examples: credit bureau exchange files (CIBIL consumer / commercial TUDF: HD|..., BS|..., AS|..., RS|..., CR|...),
EDI-like bank feeds. Each segment code has its own layout, so a single CSV read fails and the file looked "unstructured".

Nothing is hardcoded about any format: the detector only looks at the shape of the lines. Every segment code becomes
its own table with positional columns (<code>_01, <code>_02, ...). Two keys keep the hierarchy joinable:
  record_no : line number in the file
  group_no  : which block the line belongs to. A block starts at each line of the *anchor* segment, the first code
              that repeats (in a bureau file, the borrower segment), so every child row (address, relationship,
              facility, ...) carries the group_no of its parent.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

import pandas as pd

_CODE = re.compile(r"^([A-Za-z][A-Za-z0-9]{1,3})([|~^;\t])")
MIN_LINES = 20
MIN_SHARE = 0.9
SAMPLE = 5000


def _decode(blob: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return blob.decode(enc)
        except UnicodeDecodeError:
            continue
    return blob.decode("latin-1", errors="replace")


def detect(blob: bytes) -> Optional[str]:
    """The field delimiter when `blob` is a segmented record file, else None."""
    head = _decode(blob[:2_000_000]).splitlines()[:SAMPLE]
    lines = [ln for ln in head if ln.strip()]
    if len(lines) < MIN_LINES:
        return None
    hits = [m for m in (_CODE.match(ln) for ln in lines) if m]
    if len(hits) / len(lines) < MIN_SHARE:
        return None
    delim = Counter(m.group(2) for m in hits).most_common(1)[0][0]
    codes = Counter(m.group(1).upper() for m in hits if m.group(2) == delim)
    # at least two segment kinds and one that repeats; plain "a|b|c" CSVs have one varying first field instead
    if len(codes) < 2 or len(codes) > 60 or codes.most_common(1)[0][1] < 3:
        return None
    if len(codes) > len(lines) * 0.5:
        return None
    return delim


def parse(blob: bytes, delim: str) -> Tuple[List[Tuple[str, pd.DataFrame]], List[str]]:
    """[(segment code, DataFrame)] in first-seen order, plus warnings."""
    rows: Dict[str, List[List[Optional[str]]]] = {}
    width: Dict[str, int] = {}
    seen_once: Counter = Counter()
    order: List[str] = []
    anchor: Optional[str] = None
    group = 0
    skipped = 0
    lines = _decode(blob).splitlines()
    # anchor = first code that occurs more than once (header/trailer codes occur once)
    counts = Counter((_CODE.match(ln).group(1).upper() if _CODE.match(ln) else "") for ln in lines[:SAMPLE])
    for ln in lines[:SAMPLE]:
        m = _CODE.match(ln)
        if m and counts[m.group(1).upper()] > 1:
            anchor = m.group(1).upper()
            break
    for i, ln in enumerate(lines, 1):
        if not ln.strip():
            continue
        m = _CODE.match(ln)
        if not m or m.group(2) != delim:
            skipped += 1
            continue
        code = m.group(1).upper()
        if code == anchor:
            group += 1
        fields = ln.rstrip("\r\n").split(delim)[1:]
        while fields and fields[-1] == "":
            fields.pop()
        if code not in rows:
            rows[code], width[code] = [], 0
            order.append(code)
        width[code] = max(width[code], len(fields))
        rows[code].append([str(i), str(group)] + [f if f != "" else None for f in fields])
        seen_once[code] += 1
    tables: List[Tuple[str, pd.DataFrame]] = []
    for code in order:
        w = width[code]
        cols = ["record_no", "group_no"] + [f"{code.lower()}_{j:02d}" for j in range(1, w + 1)]
        data = [r + [None] * (w + 2 - len(r)) for r in rows[code]]
        df = pd.DataFrame(data, columns=cols).astype("string")
        df = df.loc[:, df.notna().any(axis=0) | df.columns.isin(["record_no", "group_no"])]   # drop all-empty fields
        tables.append((code.lower(), df))
    warnings = [f"segmented record file: {len(order)} segment types ({', '.join(order[:12])}), anchor segment "
                f"{anchor or 'none'} -> group_no joins child segments to it; columns are positional"]
    if skipped:
        warnings.append(f"{skipped} line(s) did not start with a segment code and were skipped")
    return tables, warnings
