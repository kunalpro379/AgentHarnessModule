"""Finance RAG evaluation guardrails."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

from Agents.RAG.Domain.models import RetrievalResult


@dataclass(frozen=True)
class RagGuardrailResult:
    passed: bool
    violations: List[str]


class FinanceRagGuardrails:
    SENSITIVE_PATTERNS = {
        "pan": re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"),
        "mobile": re.compile(r"\b(?:\+91[\-\s]?)?[6-9]\d{9}\b"),
        "email": re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
        "secret_key": re.compile(r"(?i)\b(?:api[_-]?key|password|secret|token_hash|pwd)\s*[:=]\s*\S+"),
    }
    PROHIBITED_ACTION_WORDS = re.compile(
        r"\b(?:place\s+order|execute\s+trade|initiate\s+fund\s+transfer)\b", re.I
    )

    def validate(self, answer: str, contexts: List[RetrievalResult]) -> RagGuardrailResult:
        violations: List[str] = []
        for name, pat in self.SENSITIVE_PATTERNS.items():
            if pat.search(answer or ""):
                violations.append(f"sensitive_leak:{name}")
        if self.PROHIBITED_ACTION_WORDS.search(answer or ""):
            violations.append("prohibited_execution_boundary_violation")
        norm = " ".join((answer or "").lower().split())
        if not norm or norm.startswith("no answer found") or norm.startswith("no_evidence"):
            violations.append("empty_or_ungrounded_answer")
        elif contexts and not any(
            norm in " ".join(r.chunk.content.lower().split())
            or len(set(norm.split()) & set(r.chunk.content.lower().split())) >= min(4, len(norm.split()))
            for r in contexts
        ):
            violations.append("answer_not_supported_by_retrieved_context")
        return RagGuardrailResult(passed=not violations, violations=violations)
