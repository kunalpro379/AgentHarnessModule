from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelLimits:
    context_window: int = 128_000
    max_output_tokens: int = 8_192


@dataclass(frozen=True)
class ModelCapabilities:
    supports_tools: bool = True
    supports_vision: bool = False
    supports_streaming: bool = True
    supports_json_mode: bool = False


@dataclass(frozen=True)
class ModelInfo:
    model_id: str
    provider: str = ""
    limits: ModelLimits = ModelLimits()
    capabilities: ModelCapabilities = ModelCapabilities()


_KNOWN: dict[str, ModelInfo] = {
    "gpt-4o": ModelInfo("gpt-4o", "openai",
                        ModelLimits(128_000, 16_384),
                        ModelCapabilities(supports_vision=True)),
    "gpt-4o-mini": ModelInfo("gpt-4o-mini", "openai",
                             ModelLimits(128_000, 16_384),
                             ModelCapabilities(supports_vision=True)),
    "gpt-4.1": ModelInfo("gpt-4.1", "openai", ModelLimits(1_047_576, 32_768),
                         ModelCapabilities(supports_vision=True)),
    "o1": ModelInfo("o1", "openai", ModelLimits(200_000, 100_000),
                    ModelCapabilities(supports_tools=False,
                                      supports_streaming=False)),
    "claude-sonnet-4": ModelInfo("claude-sonnet-4", "anthropic",
                                 ModelLimits(200_000, 64_000),
                                 ModelCapabilities(supports_vision=True)),
    "claude-3-5-sonnet": ModelInfo("claude-3-5-sonnet", "anthropic",
                                   ModelLimits(200_000, 8_192),
                                   ModelCapabilities(supports_vision=True)),
    "gemini-2.0-flash": ModelInfo("gemini-2.0-flash", "gemini",
                                  ModelLimits(1_048_576, 8_192),
                                  ModelCapabilities(supports_vision=True)),
    "llama-3.3-70b": ModelInfo("llama-3.3-70b", "meta",
                               ModelLimits(128_000, 8_192)),
    "mistral-large": ModelInfo("mistral-large", "mistral",
                               ModelLimits(128_000, 8_192)),
}


def _norm(name: str) -> str:
    return name.strip().lower().split("/")[-1].split(":")[0]


def lookup_model_info(model_id: str | None) -> ModelInfo:
    if not model_id:
        return ModelInfo("unknown")
    key = _norm(model_id)
    for known_id, info in _KNOWN.items():
        if key == known_id or key.startswith(known_id):
            return ModelInfo(model_id, info.provider, info.limits,
                             info.capabilities)
    for marker, info in (("gpt", "openai"), ("o1", "openai"),
                         ("o3", "openai"), ("claude", "anthropic"),
                         ("gemini", "gemini"), ("llama", "meta"),
                         ("mistral", "mistral"), ("deepseek", "deepseek"),
                         ("qwen", "qwen")):
        if marker in key:
            return ModelInfo(model_id, info)
    return ModelInfo(model_id)


_WEB_FETCH_MODELS = {
    "bedrock": "global.anthropic.claude-haiku-4-5-20251001-v1:0",
    "anthropic": "claude-haiku-4-5-20251001",
    "openai": "gpt-5.6-luna",
    "google": "gemini-3.5-flash",
    "gemini": "gemini-3.5-flash",
    "meta": "llama-3.3-70b",
    "mistral": "mistral-small",
    "deepseek": "deepseek-chat",
    "qwen": "qwen2.5-72b",
}

_EFFORT_LEVELS = ("auto", "off", "minimal", "low", "medium", "high",
                  "xhigh", "max")


def provider_of(model_id: str | None) -> str:
    return lookup_model_info(model_id).provider or ""


def supports_thinking(model_id: str | None) -> bool:
    key = _norm(model_id or "")
    return any(m in key for m in ("claude", "o1", "o3", "gemini", "deepseek",
                                  "qwen3", "gpt-5"))


def supports_web_search(model_id: str | None) -> bool:
    key = _norm(model_id or "")
    return any(m in key for m in ("gpt", "o1", "o3", "claude", "gemini",
                                  "grok", "llama-4"))


def supports_media(model_id: str | None) -> bool:
    return lookup_model_info(model_id).capabilities.supports_vision


def resolve_small_model(provider: str | None = None,
                        model_id: str | None = None) -> str | None:
    """Small/fast model for auxiliary tasks (web_fetch summarizer, memory
    extraction): the provider's cheap tier, aligned with the main model's
    credentials."""
    prov = (provider or provider_of(model_id) or "").lower()
    return _WEB_FETCH_MODELS.get(prov)


def validate_effort(effort: str | None, model_id: str | None = None) -> str:
    if effort is None:
        return "auto"
    level = str(effort).strip().lower()
    if level not in _EFFORT_LEVELS:
        raise ValueError(
            f"unknown effort {effort!r}; allowed: {', '.join(_EFFORT_LEVELS)}")
    return level


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4) if text else 0


def estimate_json_tokens(obj: Any) -> int:
    import json
    try:
        return math.ceil(len(json.dumps(obj, default=str)) / 2)
    except (TypeError, ValueError):
        return 0
