"""ModelRouter — picks a provider/model per request.

Features: alias resolution ("default" → gpt-4o-mini), fallback chains,
cost-tier routing, per-agent overrides, rate-limit aware.
"""
from __future__ import annotations

from typing import Any

from Agents.LLM.provider import LLMProvider, LLMRequest, LLMResponse


class RouteRule:
    """One routing rule: match → ordered candidate models."""

    def __init__(self, name: str, aliases: list[str], candidates: list[str],
                 conditions: dict[str, Any] | None = None) -> None: ...


class ModelRouter:
    def __init__(self, providers: dict[str, LLMProvider]) -> None:
        self.providers = providers
        self.aliases: dict[str, str] = {}
        self.fallbacks: dict[str, list[str]] = {}
        self.rules: list[RouteRule] = []

    def register_alias(self, alias: str, model_key: str) -> None: ...
    def set_fallbacks(self, model_key: str, chain: list[str]) -> None: ...
    def add_rule(self, rule: RouteRule) -> None: ...

    def resolve(self, model_key: str) -> tuple[LLMProvider, str]:
        """Map alias → (provider, concrete_model)."""
        ...

    async def generate(self, req: LLMRequest, model_key: str = "default") -> LLMResponse:
        """Try primary; on failure walk the fallback chain.
        Emits llm_request/llm_response events; records metrics."""
        ...

    async def stream(self, req: LLMRequest, model_key: str = "default"): ...
