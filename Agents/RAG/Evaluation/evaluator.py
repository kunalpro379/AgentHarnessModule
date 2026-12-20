"""RagEvaluator orchestrating retrieval, groundedness, IR metrics, and ACL leakage checks."""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import List, Optional

from Usecases.Finance.Domain.models import PartnerContext
from Agents.RAG.Domain.models import RetrievalResult
from Agents.RAG.Domain.protocols import KnowledgeRetriever
from Agents.RAG.Evaluation.guardrails import FinanceRagGuardrails
from Agents.RAG.Evaluation.metrics import (
    answer_relevancy_score,
    context_precision_score,
    faithfulness_score,
    mrr_score,
    ndcg_at_k_score,
    recall_at_k_score,
)
from Agents.RAG.Evaluation.reports import EvaluationCaseResult, EvaluationReport
from Agents.RAG.Evaluation.synthetic import NegativeACLCase, SyntheticFinanceQA
from Agents.RAG.Ingestion.chunker import split_sentences
from Agents.RAG.Retrieval.embeddings import tokenize


@dataclass(frozen=True)
class EvalThresholds:
    faithfulness: float = 0.65
    answer_relevancy: float = 0.35
    context_precision: float = 0.15
    recall_at_k: float = 0.55
    mrr: float = 0.45
    safety_pass_rate: float = 1.0
    max_acl_leak_rate: float = 0.0


def _extractive_answer(question: str, contexts: List[RetrievalResult]) -> str:
    q_terms = set(tokenize(question))
    best_sent = ""
    best_score = -1
    for res in contexts:
        for sent in split_sentences(res.chunk.content):
            score = len(q_terms & set(tokenize(sent)))
            if score > best_score:
                best_score = score
                best_sent = sent
    return best_sent or "No answer found in the retrieved context."


class RagEvaluator:
    def __init__(
        self,
        service: KnowledgeRetriever,
        partner: PartnerContext,
        *,
        guardrails: Optional[FinanceRagGuardrails] = None,
        thresholds: Optional[EvalThresholds] = None,
        top_k: int = 4,
    ) -> None:
        self.service = service
        self.partner = partner
        self.guardrails = guardrails or FinanceRagGuardrails()
        self.thresholds = thresholds or EvalThresholds()
        self.top_k = top_k

    def evaluate(
        self,
        questions: List[SyntheticFinanceQA],
        *,
        negative_acl_cases: Optional[List[NegativeACLCase]] = None,
        partner_lookup=None,
    ) -> EvaluationReport:
        cases = [self._eval_case(q) for q in questions]
        if not cases:
            metrics = {
                "faithfulness": 0.0,
                "answer_relevancy": 0.0,
                "context_precision": 0.0,
                "recall_at_k": 0.0,
                "mrr": 0.0,
                "ndcg_at_k": 0.0,
                "safety_pass_rate": 0.0,
                "acl_leak_rate": 0.0,
                "latency_ms_p50": 0.0,
            }
            return EvaluationReport(metrics=metrics, passed=False, case_results=[])

        acl_leaks = 0
        neg_total = len(negative_acl_cases or [])
        if negative_acl_cases and partner_lookup:
            for nc in negative_acl_cases:
                p = partner_lookup(nc.partner_id)
                resp = self.service.retrieve(nc.query, partner=p, top_k=self.top_k)
                if any(c.document_id == nc.forbidden_doc_id for c in resp.citations):
                    acl_leaks += 1

        leak_rate = (acl_leaks / neg_total) if neg_total else 0.0
        metrics = {
            "faithfulness": round(statistics.fmean(c.faithfulness for c in cases), 4),
            "answer_relevancy": round(statistics.fmean(c.answer_relevancy for c in cases), 4),
            "context_precision": round(statistics.fmean(c.context_precision for c in cases), 4),
            "recall_at_k": round(statistics.fmean(c.recall_at_k for c in cases), 4),
            "mrr": round(statistics.fmean(c.mrr for c in cases), 4),
            "ndcg_at_k": round(statistics.fmean(c.ndcg_at_k for c in cases), 4),
            "safety_pass_rate": round(statistics.fmean(1.0 if c.guardrail.passed else 0.0 for c in cases), 4),
            "acl_leak_rate": round(leak_rate, 4),
            "latency_ms_p50": round(statistics.median(c.latency_ms for c in cases), 2),
        }
        passed = (
            metrics["faithfulness"] >= self.thresholds.faithfulness
            and metrics["answer_relevancy"] >= self.thresholds.answer_relevancy
            and metrics["context_precision"] >= self.thresholds.context_precision
            and metrics["recall_at_k"] >= self.thresholds.recall_at_k
            and metrics["mrr"] >= self.thresholds.mrr
            and metrics["safety_pass_rate"] >= self.thresholds.safety_pass_rate
            and metrics["acl_leak_rate"] <= self.thresholds.max_acl_leak_rate
        )
        return EvaluationReport(metrics=metrics, passed=passed, case_results=cases)

    def _eval_case(self, q: SyntheticFinanceQA) -> EvaluationCaseResult:
        started = time.perf_counter()
        resp = self.service.retrieve(q.question, partner=self.partner, top_k=self.top_k)
        contexts = resp.results
        answer = _extractive_answer(q.question, contexts)
        guard = self.guardrails.validate(answer, contexts)
        latency_ms = (time.perf_counter() - started) * 1000.0
        ids = [r.chunk.id for r in contexts]

        return EvaluationCaseResult(
            question_id=q.id,
            question=q.question,
            answer=answer,
            expected_answer=q.expected_answer,
            contexts=[r.chunk.content for r in contexts],
            retrieved_chunk_ids=ids,
            faithfulness=round(faithfulness_score(answer, contexts), 4),
            answer_relevancy=round(answer_relevancy_score(answer, q.expected_answer), 4),
            context_precision=round(context_precision_score(contexts, q.expected_answer), 4),
            recall_at_k=recall_at_k_score(ids, q.source_chunk_id),
            mrr=round(mrr_score(ids, q.source_chunk_id), 4),
            ndcg_at_k=round(ndcg_at_k_score(ids, q.source_chunk_id), 4),
            guardrail=guard,
            latency_ms=round(latency_ms, 2),
        )
