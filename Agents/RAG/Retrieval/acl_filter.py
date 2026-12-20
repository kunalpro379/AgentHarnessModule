"""Database-level ACL pre-filter executed BEFORE ranking/scoring."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional

from Usecases.Finance.Database.repositories import KnowledgeRepository
from Usecases.Finance.Domain.models import PartnerContext
from Agents.RAG.Domain.models import KnowledgeChunk


@dataclass(frozen=True)
class ACLFilterResult:
    allowed_doc_ids: List[str]
    allowed_chunks: Dict[str, KnowledgeChunk]


class KnowledgeACLFilter:
    """Filters governed knowledge documents by approval, validity window, org scope and owner privacy."""

    def __init__(self, knowledge_repo: KnowledgeRepository) -> None:
        self.repo = knowledge_repo

    @staticmethod
    def is_document_authorized(
        doc_row: Dict[str, Any],
        partner: PartnerContext,
        today_iso: str,
    ) -> bool:
        if partner.status != "active":
            return False
        if doc_row.get("approval_status") != "approved":
            return False
        valid_from = doc_row.get("valid_from")
        valid_to = doc_row.get("valid_to")
        if valid_from and str(valid_from) > today_iso:
            return False
        if valid_to and str(valid_to) < today_iso:
            return False
        # Company knowledge (uploaded in the company admin portal) is visible only to that company.
        authority = str(doc_row.get("source_authority") or "")
        if authority.startswith("ORG:") and authority != f"ORG:{getattr(partner, 'org_id', None) or ''}":
            return False
        seg = str(doc_row.get("segment_scope") or "all_partners")
        if seg not in ("all_partners", getattr(partner, "segment", None) or "all_partners"):
            return False

        # Strict per-partner privacy isolation: partner-uploaded docs/datasets are visible ONLY to their owner
        owner = doc_row.get("owner_partner_id")
        visibility = str(doc_row.get("visibility") or "shared")
        if owner or visibility == "private_partner":
            if not owner or str(owner) != partner.partner_id:
                return False
        # Product tags are descriptive metadata only; they no longer gate access.
        return True

    def resolve_authorized_chunks(
        self,
        partner: PartnerContext,
        *,
        today_iso: Optional[str] = None,
    ) -> ACLFilterResult:
        today = today_iso or date.today().isoformat()
        if partner.status != "active":
            return ACLFilterResult(allowed_doc_ids=[], allowed_chunks={})

        docs = self.repo.list_documents(status="approved")
        authorized_docs = {
            str(d["id"]): d for d in docs if self.is_document_authorized(d, partner, today)
        }
        if not authorized_docs:
            return ACLFilterResult(allowed_doc_ids=[], allowed_chunks={})

        doc_ids = list(authorized_docs.keys())
        rows = self.repo.get_chunks_for_documents(doc_ids)

        chunks: Dict[str, KnowledgeChunk] = {}
        for r in rows:
            d = authorized_docs[str(r["document_id"])]
            try:
                tags = list(json.loads(d.get("product_tags_json") or "[]"))
            except Exception:
                tags = []
            try:
                meta = dict(json.loads(r.get("metadata_json") or "{}"))
            except Exception:
                meta = {}
            chunk = KnowledgeChunk(
                id=str(r["id"]),
                document_id=str(r["document_id"]),
                chunk_index=int(r["chunk_index"]),
                page_number=int(r["page_number"]),
                section_heading=str(r["section_heading"] or ""),
                title=str(d["title"]),
                doc_type=str(d["doc_type"]),
                source_authority=str(d["source_authority"]),
                version=str(d["version"]),
                valid_to=d.get("valid_to"),
                product_tags=tags,
                content=str(r["content"]),
                token_count=int(r["token_count"]),
                metadata=meta,
            )
            chunks[chunk.id] = chunk

        return ACLFilterResult(allowed_doc_ids=doc_ids, allowed_chunks=chunks)
