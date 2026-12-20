from __future__ import annotations

import os
from typing import Any

from Agents.Types.Messages import ModelError
from .Model import ModelProvider
from .OpenAiCompatibleModel import OpenAiCompatibleModel

NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"


class NemotronModel(OpenAiCompatibleModel):
    name = "nemotron"

    def __init__(self, model: str | None = None, api_key: str | None = None,
                 base_url: str | None = None, max_tokens: int = 4096,
                 temperature: float = 0.0, timeout: float = 120.0,
                 **kwargs: Any):
        resolved_model = model or os.environ.get(
            "NEMOTRON_MODEL", os.environ.get("HARNESS_MODEL", ""))
        resolved_key = api_key or os.environ.get("NVIDIA_API_KEY", "")
        resolved_url = base_url or os.environ.get("NVIDIA_BASE_URL", NIM_BASE_URL)
        super().__init__(model=resolved_model, base_url=resolved_url,
                         api_key=resolved_key, max_tokens=max_tokens,
                         temperature=temperature, timeout=timeout)
        if not self.api_key:
            raise ModelError("NemotronModel needs NVIDIA_API_KEY (build.nvidia.com)")
        if not self.model:
            raise ModelError("NemotronModel needs a model name (NEMOTRON_MODEL), "
                             "e.g. nvidia/llama-3.3-nemotron-super-49b-v1")
