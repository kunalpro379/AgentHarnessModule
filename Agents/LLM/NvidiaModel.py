from __future__ import annotations

import os
from typing import Any

from Agents.Types.Messages import ModelError
from .OpenAiCompatibleModel import OpenAiCompatibleModel

DEFAULT_MODEL = "moonshotai/kimi-k3.1-pro"
DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"


class NvidiaModel(OpenAiCompatibleModel):
    name = "nvidia"

    def __init__(self, model: str | None = None, api_key: str | None = None,
                 base_url: str | None = None, max_tokens: int = 4096,
                 temperature: float = 0.0, timeout: float = 120.0,
                 reasoning_effort: str | None = None, seed: int | None = None,
                 **kwargs: Any):
        key = api_key or os.environ.get("NVIDIA_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ModelError("no NVIDIA API key: set NVIDIA_API_KEY or pass api_key=")
        extra: dict[str, Any] = {}
        if reasoning_effort is not None:
            extra["reasoning_effort"] = reasoning_effort
        if seed is not None:
            extra["seed"] = seed
        super().__init__(model=model or DEFAULT_MODEL,
                         base_url=base_url or DEFAULT_BASE_URL,
                         api_key=key, max_tokens=max_tokens,
                         temperature=temperature, timeout=timeout,
                         extra_payload=extra or None, **kwargs)
