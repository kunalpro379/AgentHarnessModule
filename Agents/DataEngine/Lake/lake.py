"""Data lake on the local filesystem: Bronze (original files) and Gold (versioned Parquet datasets).

Layout:
  bronze/<tenant>/<source_id>/original/<filename>
  gold/<tenant>/datasets/<name>/v<N>/part-001.parquet
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def slug(value: str, default: str = "x") -> str:
    """Filesystem- and SQL-safe identifier fragment (no separators, no leading dots)."""
    s = _SAFE.sub("_", str(value or "")).strip("._")
    return s[:80] or default


def sql_name(value: str, default: str = "dataset") -> str:
    """Dataset names are lowercase SQL identifiers so the agent never has to quote them."""
    s = re.sub(r"[^a-z0-9_]+", "_", str(value or "").lower()).strip("_")[:60]
    if not s:
        s = default
    return "d_" + s if s[0].isdigit() else s


class DataLake:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _inside(self, p: Path) -> Path:
        p = p.resolve()
        if self.root != p and self.root not in p.parents:
            raise ValueError("path escapes the data lake")
        return p

    def locate(self, stored: str) -> Path:
        """Resolve a catalog path to a file inside THIS lake.

        Paths were stored absolute, so a dataset created under an older lake location no longer resolves after the
        lake moves. If the stored path is outside the current root (or missing) but its ``bronze/..`` or ``gold/..``
        tail exists under the current root, use that. Anything that still falls outside the root is rejected, so the
        traversal guard is preserved.
        """
        p = Path(stored).resolve()
        if (self.root == p or self.root in p.parents) and p.exists():
            return p
        parts = p.parts
        for anchor in ("gold", "bronze", "silver"):
            if anchor in parts:
                candidate = (self.root.joinpath(*parts[parts.index(anchor):])).resolve()
                if (self.root == candidate or self.root in candidate.parents) and candidate.exists():
                    return candidate
        return self._inside(p)                             # unchanged behaviour (and error) when nothing matches

    def save_bronze(self, tenant_id: str, source_id: str, filename: str, blob: bytes) -> str:
        d = self._inside(self.root / "bronze" / slug(tenant_id) / slug(source_id) / "original")
        d.mkdir(parents=True, exist_ok=True)
        target = self._inside(d / slug(Path(filename).name, "file"))
        target.write_bytes(blob)
        return str(target)

    def dataset_dir(self, tenant_id: str, name: str, version: int) -> Path:
        return self._inside(self.root / "gold" / slug(tenant_id) / "datasets" / slug(name) / f"v{int(version)}")

    def write_parquet(self, tenant_id: str, name: str, version: int, df: pd.DataFrame) -> str:
        d = self.dataset_dir(tenant_id, name, version)
        d.mkdir(parents=True, exist_ok=True)
        target = d / "part-001.parquet"
        df.to_parquet(target, index=False)
        return str(target)

    def drop_dataset_files(self, tenant_id: str, name: str) -> None:
        import shutil
        shutil.rmtree(self._inside(self.root / "gold" / slug(tenant_id) / "datasets" / slug(name)), ignore_errors=True)

    def drop_bronze(self, tenant_id: str, source_id: str) -> None:
        import shutil
        shutil.rmtree(self._inside(self.root / "bronze" / slug(tenant_id) / slug(source_id)), ignore_errors=True)

    def read_parquet(self, path: str, columns: Any = None) -> pd.DataFrame:
        return pd.read_parquet(self.locate(path), columns=columns)
