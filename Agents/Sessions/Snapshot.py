from __future__ import annotations

import json
import time
from typing import Any, Callable

from Agents.Storage.Base import Storage, run_sync


class SnapshotSessionManager:
    """Whole-agent snapshot persistence over the Storage primitive.

    Key layout (namespaced by session):
        <session>/snapshot_latest   mutable latest blob
        <session>/snapshots/<ts>-<id>  append-only history when keep_history

    snapshot_fn/restore_fn are supplied by the caller so any agent shape can
    be serialized; the manager only moves bytes.
    """

    def __init__(self, storage: Storage, session_id: str,
                 snapshot_fn: Callable[[], dict[str, Any]],
                 restore_fn: Callable[[dict[str, Any]], Any] | None = None,
                 keep_history: bool = False,
                 history_limit: int = 20) -> None:
        self.storage = storage
        self.session_id = session_id
        self.snapshot_fn = snapshot_fn
        self.restore_fn = restore_fn
        self.keep_history = keep_history
        self.history_limit = history_limit
        self._counter = 0

    def _latest_key(self) -> str:
        return f"{self.session_id}/snapshot_latest"

    def _history_key(self) -> str:
        self._counter += 1
        return (f"{self.session_id}/snapshots/"
                f"{int(time.time() * 1000)}-{self._counter:04d}")

    def save(self) -> str:
        payload = json.dumps(self.snapshot_fn(), ensure_ascii=False,
                             default=str).encode("utf-8")
        key = self._latest_key()
        run_sync(self.storage.write(key, payload))
        if self.keep_history:
            run_sync(self.storage.write(self._history_key(), payload))
            self._prune_history()
        return key

    def _prune_history(self) -> None:
        try:
            keys = run_sync(self.storage.list(f"{self.session_id}/snapshots"))
        except Exception:
            return
        excess = len(keys) - self.history_limit
        for k in keys[:max(0, excess)]:
            try:
                run_sync(self.storage.delete(k))
            except Exception:
                pass

    def load_latest(self) -> dict[str, Any] | None:
        data = run_sync(self.storage.read(self._latest_key()))
        if data is None:
            return None
        try:
            return json.loads(data.decode("utf-8"))
        except Exception:
            return None

    def restore(self) -> Any:
        payload = self.load_latest()
        if payload is None or self.restore_fn is None:
            return payload
        return self.restore_fn(payload)

    def list_snapshots(self) -> list[str]:
        try:
            return run_sync(self.storage.list(f"{self.session_id}/snapshots"))
        except Exception:
            return []
