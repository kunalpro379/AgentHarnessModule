"""Append-only audit events written inside the same transaction as the change they record."""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from Webserver.Platform.db import Tx


def record(
    t: Tx,
    action: str,
    *,
    actor: Optional[str] = None,
    org_id: Optional[str] = None,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    decision: str = "allow",
    ip: Optional[str] = None,
    detail: Optional[Dict[str, Any]] = None,
) -> None:
    t.execute(
        "INSERT INTO audit.events (actor_user_id, organization_id, action, target_type, target_id, decision, ip_address, detail_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        actor,
        org_id,
        action[:80],
        target_type,
        (str(target_id)[:64] if target_id else None),
        decision,
        (ip or "")[:45] or None,
        json.dumps(detail, ensure_ascii=False, default=str) if detail else None,
    )
