"""Evaluation reports, RAGAS JSONL export, and Markdown summary writer."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List

from Agents.RAG.Evaluation.guardrails import RagGuardrailResult


@dataclass(frozen=True)
class EvaluationCaseResult:
    question_id: str
    question: str
    answer: str
    expected_answer: str
    contexts: List[str]
    retrieved_chunk_ids: List[str]
    faithfulness: float
    answer_relevancy: float
    context_precision: float
    recall_at_k: float
    mrr: float
    ndcg_at_k: float
    guardrail: RagGuardrailResult
    latency_ms: float


@dataclass(frozen=True)
class EvaluationReport:
    metrics: Dict[str, float]
    passed: bool
    case_results: List[EvaluationCaseResult]

    def write_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "metrics": self.metrics,
            "passed": self.passed,
            "case_results": [asdict(r) for r in self.case_results],
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def to_ragas_record(result: EvaluationCaseResult) -> Dict[str, object]:
    return {
        "question": result.question,
        "answer": result.answer,
        "contexts": result.contexts,
        "ground_truth": result.expected_answer,
        "metadata": {
            "question_id": result.question_id,
            "retrieved_chunk_ids": result.retrieved_chunk_ids,
            "local_metrics": {
                "faithfulness": result.faithfulness,
                "answer_relevancy": result.answer_relevancy,
                "context_precision": result.context_precision,
                "recall_at_k": result.recall_at_k,
                "mrr": result.mrr,
                "ndcg_at_k": result.ndcg_at_k,
            },
            "guardrails": asdict(result.guardrail),
        },
    }


def write_ragas_jsonl(results: List[EvaluationCaseResult], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(to_ragas_record(r), sort_keys=True) for r in results]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def write_markdown_report(
    report: EvaluationReport,
    path: Path,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# FinKosh Finance RAG Evaluation Summary",
        "",
        f"**Status:** {'PASS' if report.passed else 'FAIL'}",
        "",
        "## Metrics",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
    ]
    for k, v in report.metrics.items():
        lines.append(f"| {k} | {v:.4f} |")
    lines.extend(
        [
            "",
            "## Cost & Latency",
            "",
            f"- Input tokens: {input_tokens}",
            f"- Output tokens: {output_tokens}",
            f"- Estimated cost: ${estimated_cost_usd:.6f}",
            f"- Evaluated cases: {len(report.case_results)}",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
