"""Synthetic QA and negative ACL test generator for Finance RAG."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from Agents.RAG.Domain.models import KnowledgeChunk
from Agents.RAG.Ingestion.chunker import split_sentences
from Agents.RAG.Retrieval.embeddings import tokenize


@dataclass(frozen=True)
class SyntheticFinanceQA:
    id: str
    question: str
    expected_answer: str
    source_chunk_id: str
    source_document_id: str


@dataclass(frozen=True)
class NegativeACLCase:
    id: str
    description: str
    query: str
    partner_id: str
    forbidden_doc_id: str


class SyntheticQAGenerator:
    def generate(self, chunks: List[KnowledgeChunk], limit: Optional[int] = None) -> List[SyntheticFinanceQA]:
        cases: List[SyntheticFinanceQA] = []
        stopwords = {"the", "and", "that", "with", "must", "shall", "should", "from", "this", "have", "into", "when"}
        for chunk in chunks:
            candidates = [s for s in split_sentences(chunk.content) if len(tokenize(s)) >= 8]
            if not candidates:
                continue
            expected = candidates[0]
            terms = [t for t in tokenize(expected) if t not in stopwords and len(t) > 3]
            topic = " ".join(terms[:5]) or chunk.section_heading or "the policy"
            cases.append(
                SyntheticFinanceQA(
                    id=f"fin-qa-{len(cases) + 1:04d}",
                    question=f"What does {chunk.title} say about {topic}?",
                    expected_answer=expected,
                    source_chunk_id=chunk.id,
                    source_document_id=chunk.document_id,
                )
            )
            if limit and len(cases) >= limit:
                break
        return cases
