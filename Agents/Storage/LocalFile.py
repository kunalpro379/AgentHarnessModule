from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any

from .Base import StorageError, StorageSearchResult, normalize_key


class LocalFileStorage:
    def __init__(self, base_dir: str | Path = "./.strands/") -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        rel = Path(*normalize_key(key).split("/"))
        full = (self.base_dir / rel).resolve()
        if not full.is_relative_to(self.base_dir):
            raise StorageError(f"key escapes storage root: {key!r}")
        return full

    async def read(self, key: str) -> bytes | None:
        path = self._path(key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError:
            return None

    async def write(self, key: str, data: bytes) -> None:
        path = self._path(key)
        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(bytes(data))
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        await asyncio.to_thread(_write)

    async def delete(self, key: str) -> bool:
        path = self._path(key)
        try:
            await asyncio.to_thread(path.unlink)
            return True
        except FileNotFoundError:
            return False

    async def list(self, prefix: str = "") -> list[str]:
        prefix = normalize_key(prefix) if prefix else ""
        base = self._path(prefix) if prefix else self.base_dir
        def _list() -> list[str]:
            if not base.exists():
                return []
            if base.is_file():
                return [prefix]
            out = []
            for p in base.rglob("*"):
                if p.is_file():
                    rel = p.relative_to(self.base_dir).as_posix()
                    if not prefix or rel == prefix or rel.startswith(prefix + "/"):
                        out.append(rel)
            return sorted(out)
        return await asyncio.to_thread(_list)

    async def search(self, query: str, strategy: str = "keyword",
                     max_results: int = 10, **kwargs: Any
                     ) -> list[StorageSearchResult]:
        from .Search import bm25_search, keyword_search
        keys = await self.list(kwargs.get("prefix", ""))
        docs: dict[str, bytes] = {}
        for key in keys:
            data = await self.read(key)
            if data is not None:
                docs[key] = data
        fn = bm25_search if strategy == "bm25" else keyword_search
        return fn(docs, query, max_results=max_results)
