from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from Agents.Types.Messages import Usage

DecisionInput = str | list[dict[str, Any]] | list[dict[str, Any]]


class UncertaintyOptions(TypedDict, total=False):
    min_confidence: float


class Question(TypedDict, total=False):
    question: str
    choices: Literal["boolean"] | list[str]
    uncertainty: bool | UncertaintyOptions


@dataclass(frozen=True)
class Uncertain:
    reason: str | None = None

    def __str__(self) -> str:
        return f"Uncertain({self.reason})" if self.reason is not None else "Uncertain"


@dataclass
class DecisionMetadata:
    latency_ms: int = 0
    provider_name: str | None = None
    model_id: str | None = None
    probabilities: dict[str, dict[str, float]] | None = None
    confidence: dict[str, float] | None = None


@dataclass
class DecisionResult:
    answers: dict[str, bool | str | Uncertain] = field(default_factory=dict)
    metadata: DecisionMetadata = field(default_factory=DecisionMetadata)
    usage: Usage | None = None
