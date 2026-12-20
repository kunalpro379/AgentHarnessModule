from __future__ import annotations

import json
from typing import Any

from Agents.Decision.decision_model import DecisionModel
from Agents.Decision.types import (
    DecisionInput,
    DecisionMetadata,
    DecisionResult,
    Question,
    Uncertain,
)
from Agents.LLM.Model import ModelProvider, with_retries
from Agents.Types.Messages import ModelError

_UNCERTAIN = "uncertain"

_SYSTEM = (
    "You answer closed questions about the provided state. For each question "
    "choose exactly one allowed option. When an 'uncertain' option is offered "
    "and no option is clearly supported, answer 'uncertain' rather than "
    "guessing. Respond with JSON only: {\"answers\": {\"<question_id>\": "
    "<answer>, ...}} where each answer is one of the listed options."
)


class LLMDecisionModel(DecisionModel):
    """DecisionModel backed by any ModelProvider via one structured call."""

    def __init__(self, model: ModelProvider):
        self.model = model
        self.provider_name = getattr(model, "name", "llm")
        self.model_id = getattr(model, "model_id", None) or getattr(model, "name", None)

    def _render_questions(self, questions: dict[str, Question]) -> str:
        lines = []
        for qid, q in questions.items():
            choices = q.get("choices")
            if choices == "boolean":
                opts = ["true", "false"]
            else:
                opts = list(choices or [])
            uncertainty = q.get("uncertainty", True)
            if uncertainty is not False:
                opts.append(_UNCERTAIN)
            lines.append(f"- id={qid!r}: {q.get('question')} options={opts}")
        return "\n".join(lines)

    def _normalize(self, value: Any, question: Question) -> bool | str | Uncertain:
        choices = question.get("choices")
        if choices == "boolean":
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip().lower() in ("true", "false"):
                return value.strip().lower() == "true"
            return Uncertain("invalid boolean answer")
        allowed = list(choices or [])
        if isinstance(value, str) and value in allowed:
            return value
        if value == _UNCERTAIN or (isinstance(value, str) and value == _UNCERTAIN):
            return Uncertain("model declined to commit")
        lowered = {c.lower(): c for c in allowed}
        if isinstance(value, str) and value.lower() in lowered:
            return lowered[value.lower()]
        return Uncertain(f"answer {value!r} not in choices")

    def _ask(self, state: DecisionInput,
             questions: dict[str, Question]) -> DecisionResult:
        if isinstance(state, str):
            state_text = state
        else:
            state_text = json.dumps(state, ensure_ascii=False, default=str)

        user = (
            f"STATE:\n{state_text[:12000]}\n\nQUESTIONS:\n"
            f"{self._render_questions(questions)}\n\nJSON answers only."
        )
        messages = [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": user},
        ]
        try:
            resp = with_retries(lambda: self.model.complete(messages, []))
        except ModelError as exc:
            raise RuntimeError(f"decision model call failed: {exc}") from exc

        raw = (resp.text or "").strip()
        data = None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end > start:
                try:
                    data = json.loads(raw[start:end + 1])
                except json.JSONDecodeError:
                    data = None
        if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
            raise RuntimeError(f"decision model returned invalid JSON: {raw[:200]!r}")

        answers: dict[str, bool | str | Uncertain] = {}
        for qid, q in questions.items():
            answers[qid] = self._normalize(data["answers"].get(qid), q)

        usage = resp.usage
        meta = DecisionMetadata(
            provider_name=self.provider_name,
            model_id=self.model_id,
        )
        return DecisionResult(answers=answers, metadata=meta, usage=usage)
