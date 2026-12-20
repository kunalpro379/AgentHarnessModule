"""LLMProviderFactory — config-string → provider instance (Abstract Factory).

`"openai:gpt-4o-mini"` or `{"provider": "openai", "model": "...", ...}`
resolves to a configured LLMProvider. Optional deps imported lazily.
"""
from __future__ import annotations

from typing import Any

from Agents.LLM.provider import LLMProvider


class LLMProviderFactory:
    _registry: dict[str, type] = {}

    @classmethod
    def register(cls, name: str, provider_cls: type) -> None: ...

    @classmethod
    def create(cls, spec: str | dict[str, Any]) -> LLMProvider:
        """spec='openai' | 'openai:gpt-4o' | {'provider':..., 'api_key':...}"""
        ...
