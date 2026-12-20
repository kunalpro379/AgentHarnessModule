"""Domain models for Advanced RAG ingestion, retrieval, graph state, and citations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class ParsedPage:
    page_number: int
    section_heading: str
    text: str


@dataclass(frozen=True)
class KnowledgeDocument:
    id: str
    doc_key: str
    title: str
    doc_type: str
    source_authority: str
    approval_status: str
    version: str
    product_tags: List[str]
    segment_scope: str = "all_partners"
    language: str = "en"
    valid_from: Optional[str] = None
    valid_to: Optional[str] = None
    checksum: str = ""
    vault_path: str = ""


@dataclass(frozen=True)
class KnowledgeChunk:
    id: str
    document_id: str
    chunk_index: int
    page_number: int
    section_heading: str
    title: str
    doc_type: str
    source_authority: str
    version: str
    valid_to: Optional[str]
    product_tags: List[str]
    content: str
    token_count: int
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Citation:
    index: int
    chunk_id: str
    document_id: str
    title: str
    version: str
    doc_type: str
    source_authority: str
    page_number: int
    section_heading: str
    valid_to: Optional[str]
    score: float
    excerpt: str


@dataclass(frozen=True)
class RetrievalResult:
    chunk: KnowledgeChunk
    score: float
    bm25_score: float
    semantic_score: float


@dataclass(frozen=True)
class KnowledgeQueryResponse:
    status: str  # answered | no_evidence
    query: str
    effective_query: str
    expanded_queries: List[str]
    results: List[RetrievalResult]
    citations: List[Citation]
    untrusted_evidence_block: str
    latency_ms: float
