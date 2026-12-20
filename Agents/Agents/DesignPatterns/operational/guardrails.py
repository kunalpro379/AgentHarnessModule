from __future__ import annotations

import json
import re
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, bounded, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

Validator = Callable[[Any], tuple[bool, str]]


class GuardrailPipeline:
    """D2 Guardrails — deterministic checks on input and output."""

    name = "guardrails"

    def __init__(self, input_validators: list[Validator] | None = None,
                 output_validators: list[Validator] | None = None,
                 max_input_chars: int = 50000, max_output_chars: int = 50000,
                 deny_patterns: list[str] | None = None):
        self.input_validators = input_validators or []
        self.output_validators = output_validators or []
        self.max_input_chars = max_input_chars
        self.max_output_chars = max_output_chars
        self.deny_patterns = [re.compile(p, re.IGNORECASE)
                              for p in (deny_patterns or [])]

    @staticmethod
    def non_empty(value: Any) -> tuple[bool, str]:
        ok = value is not None and str(value).strip() != ""
        return ok, "empty input" if not ok else ""

    @staticmethod
    def max_chars(limit: int) -> Validator:
        def _v(value: Any) -> tuple[bool, str]:
            n = len(str(value or ""))
            return n <= limit, f"exceeds {limit} chars ({n})"
        return _v

    @staticmethod
    def schema(required_keys: list[str]) -> Validator:
        def _v(value: Any) -> tuple[bool, str]:
            if not isinstance(value, dict):
                return False, "not a JSON object"
            missing = [k for k in required_keys if k not in value]
            return not missing, f"missing keys: {missing}"
        return _v

    def check_input(self, value: Any) -> tuple[bool, str]:
        text = str(value or "")
        if len(text) > self.max_input_chars:
            return False, f"input too large ({len(text)} chars)"
        for pat in self.deny_patterns:
            if pat.search(text):
                return False, f"blocked pattern: {pat.pattern}"
        for v in self.input_validators:
            ok, reason = v(value)
            if not ok:
                return False, f"input guardrail: {reason}"
        return True, ""

    def check_output(self, value: Any) -> tuple[bool, str]:
        text = str(value or "")
        if len(text) > self.max_output_chars:
            return False, f"output too large ({len(text)} chars)"
        for v in self.output_validators:
            ok, reason = v(value)
            if not ok:
                return False, f"output guardrail: {reason}"
        return True, ""

    def wrap(self, fn: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def _wrapped(value: Any) -> Any:
            ok, reason = self.check_input(value)
            if not ok:
                raise ValueError(f"guardrail blocked input: {reason}")
            out = fn(value)
            ok, reason = self.check_output(out)
            if not ok:
                raise ValueError(f"guardrail blocked output: {reason}")
            return out
        return _wrapped

    def run(self, value: Any, **kwargs: Any) -> PatternResult:
        ok, reason = self.check_input(value)
        out_ok, out_reason = self.check_output(value)
        return PatternResult(
            success=ok and out_ok,
            output=value,
            steps=[{"kind": "guardrail", "input_ok": ok, "input_reason": reason,
                    "output_ok": out_ok, "output_reason": out_reason,
                    "ts": now_ms()}],
            error="" if ok and out_ok else reason or out_reason,
        )
