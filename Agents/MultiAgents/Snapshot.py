from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

SNAPSHOT_SCHEMA_VERSION = 1


class SnapshotException(Exception):
    pass


@dataclass
class Snapshot:
    scope: str
    schema_version: int = SNAPSHOT_SCHEMA_VERSION
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    created_at: float = field(default_factory=time.time)
    data: dict[str, Any] = field(default_factory=dict)
    app_data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"scope": self.scope, "schema_version": self.schema_version,
                "id": self.id, "created_at": self.created_at,
                "data": self.data, "app_data": self.app_data}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Snapshot":
        return cls(scope=str(raw.get("scope", "")),
                   schema_version=int(raw.get("schema_version", 1)),
                   id=str(raw.get("id", "")),
                   created_at=float(raw.get("created_at", 0.0)),
                   data=dict(raw.get("data") or {}),
                   app_data=dict(raw.get("app_data") or {}))


def take_snapshot(orchestrator: Any, *,
                  app_data: dict[str, Any] | None = None) -> Snapshot:
    oid = getattr(orchestrator, "id", None) or getattr(orchestrator, "name", "")
    return Snapshot(
        scope="multiAgent",
        data={"orchestrator_id": str(oid),
              "state": orchestrator.serialize_state()},
        app_data=app_data or {})


def load_snapshot(orchestrator: Any, snapshot: Snapshot | dict[str, Any]
                  ) -> None:
    if isinstance(snapshot, dict):
        snapshot = Snapshot.from_dict(snapshot)
    if snapshot.scope != "multiAgent":
        raise SnapshotException(
            f"expected multiAgent snapshot, got {snapshot.scope!r}")
    oid = getattr(orchestrator, "id", None) or getattr(orchestrator, "name", "")
    expected = str(snapshot.data.get("orchestrator_id", ""))
    if expected and str(oid) != expected:
        raise SnapshotException(
            f"orchestrator mismatch: snapshot={expected} target={oid}")
    state = snapshot.data.get("state")
    if not isinstance(state, dict):
        raise SnapshotException("snapshot missing orchestrator state")
    orchestrator.deserialize_state(state)
