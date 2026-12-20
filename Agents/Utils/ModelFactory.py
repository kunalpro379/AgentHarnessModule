"""Config-driven model provider resolution for CLI and Webserver."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from Agents.Env import load_env
from Agents.Paths import agents_dir as _agents_dir
from Agents.Utils.RuntimeConfig import load_runtime_config


def default_model_name(workspace: Optional[Path] = None) -> str:
    """Return configured default model ID without hardcoding in code."""
    return str(load_runtime_config(workspace).get("default_model", ""))


def azure_credentials_configured() -> bool:
    """Return True when Azure OpenAI API credentials & endpoint exist in environment."""
    import os

    load_env()
    key = os.environ.get("AZURE_OPENAI_API_KEY") or os.environ.get("AZURE_OPENAI_KEY") or ""
    endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("AZURE_ENDPOINT") or ""
    return bool(key.strip() and endpoint.strip())


def resolve_model(
    model_name: Optional[str] = None,
    default_model: Optional[str] = None,
    workspace: Optional[Path] = None,
    *,
    profile: Optional[str] = None,
    max_tokens: Optional[int] = None,
    timeout: Optional[float] = None,
    provider: Optional[str] = None,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    temperature: Optional[float] = None,
):
    """Resolve UI/alias/explicit model ID via ModelRegistry and runtime.json."""
    load_env()
    import os
    from Agents.LLM import ModelRegistry

    cfg = load_runtime_config(workspace)
    aliases = cfg.get("model_aliases") or {}
    fallback = default_model or cfg.get("default_model") or None
    raw_name = model_name or ""
    target = aliases.get(raw_name, raw_name or fallback)
    forced_provider = provider
    provider = str(provider or cfg.get("default_provider")
                   or os.environ.get("HARNESS_PROVIDER", "nemotron"))

    # Profile-specific override (e.g. voice / voice_agents / call_audit using Azure OpenAI)
    prof_key = "voice" if profile in ("voice", "voice_agents") else profile
    prof_cfg = cfg.get(prof_key or "") if prof_key else None
    if isinstance(prof_cfg, dict) and not model_name and not forced_provider:
        prof_provider = str(prof_cfg.get("provider") or "").lower()
        if prof_provider in ("azure", "azure-openai") and azure_credentials_configured():
            provider = "azure"
            target = (
                prof_cfg.get("fine_tuned_model")
                or os.environ.get("AZURE_OPENAI_DEPLOYMENT")
                or os.environ.get("AZURE_DEPLOYMENT_NAME")
                or prof_cfg.get("deployment")
                or prof_cfg.get("model")
                or target
            )
        elif prof_provider and prof_provider not in ("azure", "azure-openai"):
            provider = prof_provider
            target = prof_cfg.get("fine_tuned_model") or prof_cfg.get("model") or target

    if not forced_provider and isinstance(target, str) and target.startswith("azure/"):
        provider = "azure"
        target = target[len("azure/") :]

    extra: dict = {}
    if provider in ("azure", "azure-openai"):
        key = os.environ.get("AZURE_OPENAI_API_KEY") or os.environ.get("AZURE_OPENAI_KEY") or ""
        endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT") or os.environ.get("AZURE_ENDPOINT") or ""
        api_ver = os.environ.get("AZURE_OPENAI_API_VERSION") or (prof_cfg or {}).get("api_version") or "2024-10-21"
        if key:
            extra["api_key"] = key
        if endpoint:
            extra["base_url"] = endpoint
        extra["api_version"] = api_ver
    else:
        key_env = {
            "openai": "OPENAI_API_KEY",
            "openai-compat": "OPENAI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "nemotron": "NVIDIA_API_KEY",
            "nvidia": "NVIDIA_API_KEY",
            "huggingface": "HF_TOKEN",
            "hf": "HF_TOKEN",
        }.get(provider, "NVIDIA_API_KEY")
        resolved_key = api_key or os.environ.get(key_env, "")
        if resolved_key:
            extra["api_key"] = resolved_key
    if base_url:
        extra["base_url"] = base_url
    if temperature is not None:
        extra["temperature"] = temperature
    if max_tokens is not None:
        extra["max_tokens"] = max_tokens
    if timeout is not None:
        extra["timeout"] = timeout
    return ModelRegistry.create(provider, model=target, **extra)


def resolve_voice_model(
    model_name: Optional[str] = None,
    workspace: Optional[Path] = None,
    *,
    use_finetuned: bool = True,
    max_tokens: Optional[int] = None,
    timeout: Optional[float] = None,
):
    """Resolve the VoiceAgents / CallAudit model (uses Base Agent NVIDIA Nemotron by default)."""
    load_env()

    cfg = load_runtime_config(workspace)
    vcfg = dict(cfg.get("voice") or {})
    provider = str(vcfg.get("provider", "nemotron")).strip().lower()
    explicit = model_name
    if not explicit and use_finetuned and vcfg.get("fine_tuned_model"):
        ft = str(vcfg["fine_tuned_model"]).strip()
        if ft:
            explicit = f"azure/{ft}" if provider in ("azure", "azure-openai") else ft
    if not explicit:
        explicit = str(vcfg.get("model") or cfg.get("default_model") or "nvidia/nemotron-3.5-super-vl-120b-a12b")
    if explicit.startswith(("gpt-", "ft:")) and provider in ("azure", "azure-openai") and azure_credentials_configured():
        explicit = f"azure/{explicit}"
    return resolve_model(
        model_name=explicit,
        workspace=workspace,
        profile="voice_agents" if provider in ("azure", "azure-openai") else None,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def build_cli_model(args) -> object:
    """Instantiate model provider from parsed CLI arguments and runtime.json defaults."""
    load_env()
    import os
    from Agents.LLM import ModelRegistry

    if args.provider == "scripted":
        from Agents.LLM.HuggingFaceModel import ScriptedModel

        replies = [line.strip() for line in sys.stdin if line.strip()] if not args.task else []
        return ScriptedModel(replies)

    ws_arg = getattr(args, "workspace", ".")
    ws_path = Path(ws_arg).resolve() if ws_arg else None
    cfg = load_runtime_config(ws_path if ws_path and _agents_dir(ws_path).is_dir() else None)
    aliases = cfg.get("model_aliases") or {}
    raw_model = getattr(args, "model", None)
    if raw_model:
        target_model = aliases.get(raw_model, raw_model)
    elif args.provider == str(cfg.get("default_provider", "nemotron")):
        target_model = cfg.get("default_model") or None
    else:
        target_model = os.environ.get("HARNESS_MODEL") or None

    extra = {"api_key": args.api_key} if getattr(args, "api_key", None) else {}
    return ModelRegistry.create(args.provider, model=target_model, **extra)
