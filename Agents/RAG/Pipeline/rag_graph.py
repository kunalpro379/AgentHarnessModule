"""Enterprise-RAG style state-machine runner: guard -> retrieve -> route -> compose -> validate."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from Usecases.Finance.Domain.models import PartnerContext
from Usecases.Finance.Security.policy_gate import PolicyGate
from Agents.RAG.Domain.models import Citation, KnowledgeQueryResponse
from Agents.RAG.Domain.protocols import KnowledgeRetriever
from Agents.RAG.Ingestion.chunker import split_sentences
from Agents.RAG.Retrieval.embeddings import tokenize


@dataclass
class RagGraphState:
    question: str
    partner: PartnerContext
    history: List[Dict[str, Any]] = field(default_factory=list)
    retrieval: Optional[KnowledgeQueryResponse] = None
    answer: str = ""
    status: str = "pending"
    citations: List[Citation] = field(default_factory=list)
    blocked_reason: Optional[str] = None


def _extractive_compose(question: str, retrieval: KnowledgeQueryResponse) -> str:
    """Deterministic fallback answer composer when no generative callback is supplied."""
    q_terms = set(tokenize(question))
    best_sent = ""
    best_cite: Optional[Citation] = None
    best_score = -1
    for res, cite in zip(retrieval.results, retrieval.citations):
        for sent in split_sentences(res.chunk.content):
            score = len(q_terms & set(tokenize(sent)))
            if score > best_score:
                best_score = score
                best_sent = sent
                best_cite = cite
    if not best_sent:
        return "I could not find supporting evidence in documents you are authorized to access."
    if best_cite:
        return f"{best_sent} [{best_cite.title}, v{best_cite.version}]"
    return best_sent


class RagGraphRunner:
    """Deterministic state-machine RAG runner with guard, ACL retrieval, no-evidence & output check."""

    def __init__(
        self,
        *,
        retriever: KnowledgeRetriever,
        policy_gate: Optional[PolicyGate] = None,
        answer_fn: Optional[Callable[[str, KnowledgeQueryResponse, List[Dict[str, Any]]], str]] = None,
    ) -> None:
        self.retriever = retriever
        self.policy = policy_gate or PolicyGate()
        self.answer_fn = answer_fn

    def run(
        self,
        *,
        question: str,
        partner: PartnerContext,
        history: Optional[List[Dict[str, Any]]] = None,
        top_k: Optional[int] = None,
    ) -> RagGraphState:
        state = RagGraphState(question=question, partner=partner, history=list(history or []))

        # Node 1: Guard input
        pre = self.policy.check_input(state.question, partner)
        if not pre.allowed:
            state.status = "guardrail_blocked"
            state.blocked_reason = pre.reason
            state.answer = pre.safe_message or "Blocked by input guardrail."
            return state

        # Node 2: Retrieve (ACL pre-filter -> Rewrite -> Hybrid RRF -> MMR -> Rerank)
        ret = self.retriever.retrieve(state.question, partner=partner, history=state.history, top_k=top_k)
        state.retrieval = ret
        state.citations = list(ret.citations)

        # Node 3: Route (no_evidence | generate)
        if ret.status == "no_evidence" or not ret.results:
            state.status = "no_evidence"
            state.answer = "I could not find supporting evidence in documents you are authorized to access."
            return state

        # Node 4: Generate / Compose
        if self.answer_fn is not None:
            state.answer = self.answer_fn(state.question, ret, state.history)
        else:
            state.answer = _extractive_compose(state.question, ret)
        state.status = "answered"

        # Node 5: Validate output (personal identifiers masked first, secrets still blocked)
        if hasattr(self.policy, "redact_output"):
            state.answer, _ = self.policy.redact_output(state.answer)
        post = self.policy.check_output(state.answer)
        if not post.allowed:
            state.status = "guardrail_blocked"
            state.blocked_reason = post.reason
            state.answer = post.safe_message or "Response blocked by output guardrail."
            state.citations = []
        return state
