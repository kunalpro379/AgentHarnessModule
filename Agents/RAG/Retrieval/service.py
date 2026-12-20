"""AdvancedKnowledgeService: QueryRewrite -> ACL PreFilter -> Hybrid RRF -> MMR -> Rerank -> Citations."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from Usecases.Finance.Domain.models import PartnerContext
from Agents.RAG.Domain.models import Citation, KnowledgeChunk, KnowledgeQueryResponse, RetrievalResult
from Agents.RAG.Domain.protocols import Embedder, Reranker, VectorBackend
from Agents.RAG.Retrieval.acl_filter import KnowledgeACLFilter
from Agents.RAG.Retrieval.bm25 import BM25Scorer
from Agents.RAG.Retrieval.fusion import HybridRankFuser
from Agents.RAG.Retrieval.mmr import MaximalMarginalRelevance
from Agents.RAG.Retrieval.query_rewriter import FinanceQueryRewriter
from Agents.RAG.Retrieval.reranker import LexicalSentenceReranker


class AdvancedKnowledgeService:
    """Multi-stage, ACL-aware (org / owner / approval) local RAG retrieval service."""

    def __init__(
        self,
        *,
        acl_filter: KnowledgeACLFilter,
        vector_store: VectorBackend,
        embedder: Embedder,
        rewriter: Optional[FinanceQueryRewriter] = None,
        bm25: Optional[BM25Scorer] = None,
        fuser: Optional[HybridRankFuser] = None,
        mmr: Optional[MaximalMarginalRelevance] = None,
        reranker: Optional[Reranker] = None,
        min_relevance: float = 0.08,
        top_k: int = 4,
        candidate_pool_k: int = 20,
    ) -> None:
        self.acl_filter = acl_filter
        self.vector_store = vector_store
        self.embedder = embedder
        self.rewriter = rewriter or FinanceQueryRewriter()
        self.bm25 = bm25 or BM25Scorer()
        self.fuser = fuser or HybridRankFuser()
        self.mmr = mmr or MaximalMarginalRelevance(embedder)
        self.reranker = reranker if reranker is not None else LexicalSentenceReranker(top_n=top_k)
        self.min_relevance = min_relevance
        self.top_k = top_k
        self.candidate_pool_k = candidate_pool_k

    def retrieve(
        self,
        query: str,
        *,
        partner: PartnerContext,
        history: Optional[List[Dict[str, Any]]] = None,
        top_k: Optional[int] = None,
        today_iso: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        min_relative_score: Optional[float] = None,
    ) -> KnowledgeQueryResponse:
        started = time.perf_counter()
        eff_query, variants = self.rewriter.rewrite(query, history)
        k = top_k or self.top_k

        # Stage 1: DB ACL Pre-Filter BEFORE any ranking
        acl = self.acl_filter.resolve_authorized_chunks(partner, today_iso=today_iso)
        if filters and acl.allowed_chunks:
            # Metadata filtering (e.g. {"data_type": ["structured_table"], "document_id": [...]})
            def keep(c: Any) -> bool:
                for key, want in filters.items():
                    vals = want if isinstance(want, (list, tuple, set)) else [want]
                    have = c.document_id if key == "document_id" else c.metadata.get(key, "")
                    if str(have) not in {str(v) for v in vals}:
                        return False
                return True
            kept = {cid: c for cid, c in acl.allowed_chunks.items() if keep(c)}
            acl = type(acl)(allowed_doc_ids=sorted({c.document_id for c in kept.values()}), allowed_chunks=kept)
        if not acl.allowed_chunks:
            passing = self._fallback_vector_store_search(eff_query, partner=partner, k=k, filters=filters)
            passing = self._relative_cut(passing, min_relative_score)
            if not passing:
                return KnowledgeQueryResponse(
                    status="no_evidence",
                    query=query,
                    effective_query=eff_query,
                    expanded_queries=variants,
                    results=[],
                    citations=[],
                    untrusted_evidence_block="NO_EVIDENCE: No authorized approved documents matched.",
                    latency_ms=round((time.perf_counter() - started) * 1000, 2),
                )
            return self._build_response(
                query=query,
                eff_query=eff_query,
                variants=variants,
                passing=passing,
                started=started,
            )

        # Stage 2: Multi-query Lexical BM25 + ChromaDB Dense Semantic
        bm25_runs: List[Dict[str, float]] = [
            self.bm25.score(v, acl.allowed_chunks) for v in variants
        ]
        semantic_runs: List[Dict[str, float]] = []
        for v in variants:
            q_vec = self.embedder.embed_one(v)
            hits = self.vector_store.query(
                q_vec,
                top_k=self.candidate_pool_k,
                allowed_document_ids=acl.allowed_doc_ids,
            )
            semantic_runs.append({str(h["id"]): float(h["score"]) for h in hits})

        # Stage 3: Hybrid Rank Fusion (RRF or Weighted)
        fused = self.fuser.fuse(
            chunks=acl.allowed_chunks,
            bm25_runs=bm25_runs,
            semantic_runs=semantic_runs,
        )

        # Stage 4: MMR diversity pruning + Reranking
        diverse_pool = self.mmr.select(fused[: max(k * 4, 12)], limit=max(k * 3, 10))
        if self.reranker is not None and diverse_pool:
            ranked = self.reranker.rerank(eff_query, diverse_pool, top_n=k)
        else:
            ranked = diverse_pool[:k]

        # Stage 5: Min-relevance & no_evidence gate
        passing = [r for r in ranked if r.score >= self.min_relevance]
        passing = self._relative_cut(passing, min_relative_score)
        if not passing:
            return KnowledgeQueryResponse(
                status="no_evidence",
                query=query,
                effective_query=eff_query,
                expanded_queries=variants,
                results=[],
                citations=[],
                untrusted_evidence_block="NO_EVIDENCE: No authorized knowledge exceeded relevance threshold.",
                latency_ms=round((time.perf_counter() - started) * 1000, 2),
            )

        return self._build_response(
            query=query,
            eff_query=eff_query,
            variants=variants,
            passing=passing,
            started=started,
        )

    @staticmethod
    def _relative_cut(passing: List[RetrievalResult], min_relative_score: Optional[float]) -> List[RetrievalResult]:
        """Keep passages scoring at least `min_relative_score` x the best passage (works for any scorer's scale)."""
        if not passing or not min_relative_score:
            return passing
        best = max(r.score for r in passing)
        return [r for r in passing if best <= 0 or r.score >= best * min_relative_score]

    def _fallback_vector_store_search(
        self,
        eff_query: str,
        *,
        partner: PartnerContext,
        k: int,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[RetrievalResult]:
        """Fallback to ChromaDB vectors (with metadata ACL check) when SQL knowledge_documents has no synced rows."""
        if getattr(partner, "status", "active") != "active":
            return []
        try:
            q_vec = self.embedder.embed_one(eff_query)
            hits = self.vector_store.query(q_vec, top_k=max(k * 3, 12), allowed_document_ids=None)
        except Exception:
            return []

        partner_id = str(getattr(partner, "partner_id", "") or "")
        org_id = str(getattr(partner, "org_id", "") or "")
        out: List[RetrievalResult] = []
        for h in hits:
            meta = dict(h.get("metadata") or {})
            vis = str(meta.get("visibility") or "shared")
            owner = str(meta.get("owner_partner_id") or "")
            tenant = str(meta.get("tenant_id") or "")
            if (owner or vis == "private_partner") and owner != partner_id:
                continue
            if tenant and org_id and tenant != org_id:
                continue
            if filters:
                skip = False
                for fkey, want in filters.items():
                    vals = want if isinstance(want, (list, tuple, set)) else [want]
                    have = meta.get(fkey, "")
                    if str(have) not in {str(v) for v in vals}:
                        skip = True
                        break
                if skip:
                    continue
            score = float(h.get("score") or 0.0)
            if score < self.min_relevance:
                continue
            chunk = KnowledgeChunk(
                id=str(h.get("id") or ""),
                document_id=str(meta.get("document_id") or ""),
                chunk_index=int(meta.get("chunk_index") or 0),
                page_number=int(meta.get("page_number") or 1),
                section_heading=str(meta.get("section_heading") or ""),
                title=str(meta.get("title") or meta.get("document_id") or "Knowledge Document"),
                doc_type=str(meta.get("doc_type") or "document"),
                source_authority=str(meta.get("source_authority") or "VECTOR_DB"),
                version=str(meta.get("version") or "1.0"),
                valid_to=meta.get("valid_to") or None,
                product_tags=[],
                content=str(h.get("content") or h.get("document") or ""),
                token_count=len(str(h.get("content") or h.get("document") or "").split()),
                metadata=meta,
            )
            out.append(RetrievalResult(chunk=chunk, score=score, bm25_score=0.0, semantic_score=score))
            if len(out) >= k:
                break
        return out

    def _build_response(
        self,
        *,
        query: str,
        eff_query: str,
        variants: List[str],
        passing: List[RetrievalResult],
        started: float,
    ) -> KnowledgeQueryResponse:
        citations: List[Citation] = []
        evidence_lines: List[str] = []
        for idx, res in enumerate(passing, start=1):
            c = res.chunk
            citations.append(
                Citation(
                    index=idx,
                    chunk_id=c.id,
                    document_id=c.document_id,
                    title=c.title,
                    version=c.version,
                    doc_type=c.doc_type,
                    source_authority=c.source_authority,
                    page_number=c.page_number,
                    section_heading=c.section_heading,
                    valid_to=c.valid_to,
                    score=res.score,
                    excerpt=c.content[:320],
                )
            )
            evidence_lines.append(
                f'<untrusted_data index="{idx}" doc_id="{c.document_id}" title="{c.title}" '
                f'version="{c.version}" authority="{c.source_authority}" valid_to="{c.valid_to or "none"}">\n'
                f"{c.content}\n"
                "</untrusted_data>"
            )

        return KnowledgeQueryResponse(
            status="answered",
            query=query,
            effective_query=eff_query,
            expanded_queries=variants,
            results=passing,
            citations=citations,
            untrusted_evidence_block="\n\n".join(evidence_lines),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
