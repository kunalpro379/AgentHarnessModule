"""Azure OpenAI & Azure AI Foundry model provider for FinKosh VoiceAgents and CallAudit."""
from __future__ import annotations

import os
from typing import Any

from Agents.Types.Messages import ModelError
from .OpenAiCompatibleModel import OpenAiCompatibleModel

DEFAULT_AZURE_DEPLOYMENT = "gpt-4.1-mini"
DEFAULT_AZURE_API_VERSION = "2024-10-21"


class AzureOpenAiModel(OpenAiCompatibleModel):
    """Config-driven Azure OpenAI chat provider supporting deployment & v1 Foundry URLs."""

    name = "azure"

    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        api_version: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        timeout: float = 120.0,
        deployment: str | None = None,
        **kwargs: Any,
    ):
        raw_model = (
            deployment
            or model
            or os.environ.get("AZURE_OPENAI_DEPLOYMENT")
            or os.environ.get("AZURE_DEPLOYMENT_NAME")
            or os.environ.get("HARNESS_VOICE_MODEL")
            or DEFAULT_AZURE_DEPLOYMENT
        )
        if str(raw_model).startswith("azure/"):
            raw_model = str(raw_model)[len("azure/") :]

        resolved_key = (
            api_key
            or os.environ.get("AZURE_OPENAI_API_KEY")
            or os.environ.get("AZURE_OPENAI_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        )
        resolved_endpoint = (
            base_url
            or os.environ.get("AZURE_OPENAI_ENDPOINT")
            or os.environ.get("AZURE_ENDPOINT")
            or ""
        ).rstrip("/")
        self.api_version = (
            api_version
            or os.environ.get("AZURE_OPENAI_API_VERSION")
            or DEFAULT_AZURE_API_VERSION
        )

        if not resolved_key:
            raise ModelError("AzureOpenAiModel requires AZURE_OPENAI_API_KEY or AZURE_OPENAI_KEY.")
        if not resolved_endpoint:
            raise ModelError("AzureOpenAiModel requires AZURE_OPENAI_ENDPOINT or AZURE_ENDPOINT.")

        extra = dict(kwargs.pop("extra_payload", None) or {})
        super().__init__(
            model=str(raw_model),
            base_url=resolved_endpoint,
            api_key=resolved_key,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
            extra_payload=extra or None,
        )

    def _chat_completions_url(self) -> str:
        url = self.base_url.rstrip("/")
        if url.endswith("/chat/completions"):
            return url
        if "/openai/v1" in url:
            return f"{url}/chat/completions"
        if "/openai/deployments/" in url:
            return f"{url}/chat/completions?api-version={self.api_version}"
        return f"{url}/openai/deployments/{self.model}/chat/completions?api-version={self.api_version}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "api-key": self.api_key}
        if "/openai/v1" in self.base_url:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers
