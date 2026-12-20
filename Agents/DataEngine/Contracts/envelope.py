"""Ingestion Envelope: the metadata every uploaded or fetched source carries into the pipeline."""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict


def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


@dataclass
class IngestionEnvelope:
    tenant_id: str
    filename: str
    source_type: str                      # file | web | database
    content_hash: str
    source_id: str = field(default_factory=lambda: "src_" + uuid.uuid4().hex[:12])
    received_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def for_file(cls, tenant_id: str, filename: str, blob: bytes, **metadata: Any) -> "IngestionEnvelope":
        if not tenant_id or not str(tenant_id).strip():
            raise ValueError("tenant_id is required")
        return cls(tenant_id=str(tenant_id), filename=filename, source_type="file",
                   content_hash=sha256_bytes(blob), metadata=dict(metadata))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
