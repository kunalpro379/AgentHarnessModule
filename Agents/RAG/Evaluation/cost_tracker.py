"""Token & evaluation cost estimation tracker."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from Agents.RAG.Evaluation.reports import EvaluationCaseResult
from Agents.RAG.Retrieval.embeddings import tokenize


@dataclass(frozen=True)
class CostEstimate:
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float


class CostTracker:
    def __init__(self, input_cost_per_1k: float = 0.0001, output_cost_per_1k: float = 0.0003) -> None:
        self.input_cost_per_1k = input_cost_per_1k
        self.output_cost_per_1k = output_cost_per_1k

    def estimate(self, results: List[EvaluationCaseResult]) -> CostEstimate:
        in_toks = 0
        out_toks = 0
        for r in results:
            in_toks += len(tokenize(r.question)) + sum(len(tokenize(c)) for c in r.contexts)
            out_toks += len(tokenize(r.answer))
        cost = (in_toks / 1000.0) * self.input_cost_per_1k + (out_toks / 1000.0) * self.output_cost_per_1k
        return CostEstimate(input_tokens=in_toks, output_tokens=out_toks, estimated_cost_usd=round(cost, 8))
