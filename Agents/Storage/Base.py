from __future__ import annotations

import builtins
import re
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class StorageError(Exception):
    pass


@dataclass
class StorageSearchResult:
    key: str
    score: float
    data: bytes | None = field(default=None, repr=False)


def normalize_key(key: str) -> str:
    key = str(key).replace("\\", "/")
    if ".." in key.split("/"):
        raise StorageError(f"key {key!r} contains '..' segment")
    key = re.sub(r"/+", "/", key).strip("/")
    if not key:
        raise StorageError("empty storage key")
    return key


@runtime_checkable
class Storage(Protocol):
    async def read(self, key: str) -> bytes | None: ...
    async def write(self, key: str, data: bytes) -> None: ...
    async def delete(self, key: str) -> bool: ...
    async def list(self, prefix: str = "") -> list[str]: ...
    async def search(self, query: str, **kwargs: Any) -> list[StorageSearchResult]: ...


class InMemoryStorage:
    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    async def read(self, key: str) -> bytes | None:
        return self._data.get(normalize_key(key))

    async def write(self, key: str, data: bytes) -> None:
        self._data[normalize_key(key)] = bytes(data)

    async def delete(self, key: str) -> bool:
        return self._data.pop(normalize_key(key), None) is not None

    async def list(self, prefix: str = "") -> list[str]:
        prefix = normalize_key(prefix) if prefix else ""
        return sorted(k for k in self._data
                      if k == prefix or k.startswith(prefix + "/")
                      or (prefix and prefix in k))

    async def search(self, query: str, **kwargs: Any) -> list[StorageSearchResult]:
        from .Search import keyword_search
        return keyword_search(dict(self._data), query,
                              max_results=int(kwargs.get("max_results", 10)))


def run_sync(coro):
    try:
        import asyncio
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            return ex.submit(asyncio.run, coro).result()
    return asyncio.run(coro)
