from __future__ import annotations

import itertools
import re
from typing import Iterable

_ids = itertools.count(1)


def new_id(prefix: str) -> str:
    return f"{prefix}{next(_ids):05d}"


def reset_ids() -> None:
    global _ids
    _ids = itertools.count(1)


def skip_ids_in(ids: Iterable[str]) -> None:
    global _ids
    numbers = [int(m[0]) for i in ids if (m := re.search(r"\d+$", i))]
    start = next(_ids)
    _ids = itertools.count(max([start, *(n + 1 for n in numbers)]))
