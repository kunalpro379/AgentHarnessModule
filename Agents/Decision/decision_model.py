from __future__ import annotations

import abc
import json
import time
from typing import Any

from Agents.Decision.types import (
    DecisionInput,
    DecisionMetadata,
    DecisionResult,
    Question,
    Uncertain,
)


def _validate_questions(questions: dict[str, Question]) -> None:
    if not questions:
        raise ValueError("questions map must not be empty")
    for qid, q in questions.items():
        if not isinstance(q, dict) or not q.get("question"):
            raise ValueError(f"question {qid!r} missing 'question' text")
        choices = q.get("choices")
        if choices != "boolean":
            if not isinstance(choices, list) or not choices:
                raise ValueError(
                    f"question {qid!r} choices must be 'boolean' or a non-empty list")
            if len(set(choices)) != len(choices):
                raise ValueError(f"question {qid!r} has duplicate choices")


class DecisionModel(abc.ABC):
    """Abstract base for answering closed questions over a state."""

    @abc.abstractmethod
    def _ask(self, state: DecisionInput,
             questions: dict[str, Question]) -> DecisionResult:
        pass

    def ask(self, state: DecisionInput,
            questions: dict[str, Question], **kwargs: Any) -> DecisionResult:
        _validate_questions(questions)
        start = time.time()
        result = self._ask(state, questions)
        result.metadata.latency_ms = int((time.time() - start) * 1000)
        if result.metadata.provider_name is None:
            result.metadata.provider_name = getattr(self, "provider_name", None)
        return result
