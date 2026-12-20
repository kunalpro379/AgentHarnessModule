from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, WorkerFn, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider


class QueryDecomposer:
    """A4 Query Decomposition — split, answer parts (optionally parallel), recompose."""

    name = "query_decomposition"

    DECOMP_SYSTEM = (
        "Decompose the request into 2-{n} independent sub-questions whose answers "
        "fully cover the request. Respond with JSON: "
        "{{\"subquestions\": [\"...\"]}}. If the request is atomic return one item."
    )

    SYNTH_SYSTEM = (
        "Synthesize the sub-answers into one coherent final response to the "
        "original request. Preserve facts, resolve conflicts explicitly, "
        "and note anything still unknown."
    )

    def __init__(self, model: ModelProvider, max_parts: int = 4,
                 answer_fn: WorkerFn | None = None, parallel: bool = True):
        self.model = model
        self.max_parts = bounded(max_parts, 1, 8, 4)
        self.answer_fn = answer_fn
        self.parallel = parallel

    def _answer_one(self, question: str) -> Any:
        if self.answer_fn is not None:
            return self.answer_fn(question)
        return call_text(
            self.model,
            "Answer the sub-question precisely and completely. Use only facts "
            "you are confident about; say 'unknown' rather than invent.",
            question,
        )

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        try:
            data = call_json(
                self.model,
                self.DECOMP_SYSTEM.format(n=self.max_parts),
                task,
            )
        except Exception as exc:
            return PatternResult(success=False, error=f"decomposition failed: {exc}")

        questions = data.get("subquestions") if isinstance(data, dict) else data
        if not isinstance(questions, list) or not questions:
            return PatternResult(success=False, error="no sub-questions produced")
        questions = [str(q) for q in questions[: self.max_parts]]

        if self.parallel and len(questions) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(len(questions), 4)) as pool:
                answers = list(pool.map(self._safe_answer, questions))
        else:
            answers = [self._safe_answer(q) for q in questions]

        for i, (q, a) in enumerate(zip(questions, answers), 1):
            steps.append({"kind": "answer", "part": i, "question": q,
                          "ok": not (isinstance(a, dict) and a.get("error")),
                          "ts": now_ms()})

        synthesis_input = json.dumps(
            [{"question": q, "answer": a} for q, a in zip(questions, answers)],
            ensure_ascii=False, default=str)[:12000]
        try:
            output = call_text(
                self.model, self.SYNTH_SYSTEM,
                f"ORIGINAL REQUEST: {task}\nSUB-ANSWERS:\n{synthesis_input}",
            )
        except Exception as exc:
            return PatternResult(success=False, error=f"synthesis failed: {exc}",
                                 steps=steps)

        return PatternResult(
            success=True,
            output=output,
            steps=steps,
            metadata={"subquestions": questions, "answers": answers},
        )

    def _safe_answer(self, question: str) -> Any:
        try:
            return self._answer_one(question)
        except Exception as exc:
            return {"error": str(exc)}
