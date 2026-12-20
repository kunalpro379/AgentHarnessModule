from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class Stash:
    """File-backed L1 stash for offloaded context content."""

    def __init__(self, root: str | Path, namespace: str = ""):
        base = Path(root) / "stash"
        self.dir = base / namespace if namespace else base
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_./" else "_" for c in key)
        return self.dir / safe

    def store(self, key: str, data: Any, *, keep_existing: bool = False) -> str:
        path = self._path(key)
        if keep_existing and path.exists():
            return key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, default=str),
                        encoding="utf-8")
        return key

    def read(self, key: str) -> Any:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return path.read_text(encoding="utf-8")

    def keys(self, prefix: str = "") -> list[str]:
        if not self.dir.exists():
            return []
        return sorted(
            str(p.relative_to(self.dir)).replace("\\", "/")
            for p in self.dir.rglob("*") if p.is_file()
            and str(p.relative_to(self.dir)).replace("\\", "/").startswith(prefix)
        )
