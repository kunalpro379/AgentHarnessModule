"""Per-user document storage for small memory files (graph, preferences, HITL, threads, ...).

``UserDocumentStore`` is the protocol the memory engine uses for its JSON documents.
``JsonUserFileStore`` keeps one folder per user (``<root>/<safe user id>/<filename>``);
``InMemoryUserDocStore`` is used when no directory is configured (tests, ephemeral agents).
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol


def safe_id(raw: str) -> str:
    """File/collection-safe owner id (same rule the existing on-disk layout uses)."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", (raw or "default").strip())[:96] or "default"


class UserDocumentStore(Protocol):
    def read_json(self, owner: str, filename: str, default: Any) -> Any: ...
    def write_json(self, owner: str, filename: str, payload: Any) -> None: ...
    def append_jsonl(self, owner: str, filename: str, record: Dict[str, Any]) -> None: ...
    def user_dir(self, owner: str) -> Optional[Path]: ...


class JsonUserFileStore:
    """JSON files in ``root/<owner>/``; writes are atomic (temp file + replace)."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def user_dir(self, owner: str) -> Path:
        d = self.root / safe_id(owner)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def read_json(self, owner: str, filename: str, default: Any) -> Any:
        p = self.user_dir(owner) / filename
        if not p.is_file():
            return default
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return default

    def write_json(self, owner: str, filename: str, payload: Any) -> None:
        with self._lock:
            p = self.user_dir(owner) / filename
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            tmp.replace(p)

    def append_jsonl(self, owner: str, filename: str, record: Dict[str, Any]) -> None:
        with self._lock:
            p = self.user_dir(owner) / filename
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


class InMemoryUserDocStore:
    """Process-local document store (nothing touches disk)."""

    def __init__(self) -> None:
        self._docs: Dict[tuple, Any] = {}
        self._logs: Dict[tuple, List[Dict[str, Any]]] = {}
        self._lock = threading.RLock()

    def user_dir(self, owner: str) -> Optional[Path]:
        return None

    def read_json(self, owner: str, filename: str, default: Any) -> Any:
        with self._lock:
            val = self._docs.get((owner, filename))
            return json.loads(json.dumps(val, default=str)) if val is not None else default

    def write_json(self, owner: str, filename: str, payload: Any) -> None:
        with self._lock:
            self._docs[(owner, filename)] = json.loads(json.dumps(payload, default=str))

    def append_jsonl(self, owner: str, filename: str, record: Dict[str, Any]) -> None:
        with self._lock:
            self._logs.setdefault((owner, filename), []).append(dict(record))
