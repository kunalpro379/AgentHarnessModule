"""Pure canonical Harness builder shared by CLI (Application/main.py) and Webserver."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable, Optional, Tuple

_SUBAGENT_STREAM_TLS = threading.local()

from Agents.Utils.ModelFactory import resolve_model, resolve_voice_model
from Agents.Utils.ResourceLoader import discover_plugins, get_mcp_registry
from Agents.Utils.RuntimeConfig import (
    a2a_endpoints_from_env,
    harness_root,
    load_agent_roster,
    load_runtime_config,
)


def _parse_risk(name: str, fallback):
    from Agents.HITL.Permission import Risk

    lookup = {
        "read": Risk.READ,
        "workspace_write": Risk.WORKSPACE_WRITE,
        "external": Risk.EXTERNAL,
        "dangerous": Risk.DANGEROUS,
    }
    return lookup.get(str(name).strip().lower(), fallback)


def _build_hitl_policy(
    ws_path: Path,
    hitl_approver: Optional[Callable[[str, dict, Any], bool]],
    auto_approve: str = "workspace_write",
    deny_above: str = "dangerous",
):
    if hitl_approver is None:
        return None
    from Agents.HITL.Permission import Risk
    from Agents.HITL.Policy import PermissionPolicy, PermissionStore
    from Agents.Paths import state_dir

    store = PermissionStore(state_dir(ws_path) / "permissions.json")

    def _wrapped(name: str, arguments: dict, risk: Any) -> Any:
        if name != "__ask_human__" and store.allows(name):
            return True
        return hitl_approver(name, arguments, risk)

    return PermissionPolicy(
        auto_approve=_parse_risk(auto_approve, Risk.WORKSPACE_WRITE),
        approver=_wrapped,
        deny_above=_parse_risk(deny_above, Risk.DANGEROUS),
    )


def build_harness(
    *,
    workspace: Path,
    model: Optional[Any] = None,
    model_name: Optional[str] = None,
    config: Optional[Any] = None,
    tools: Optional[Any] = None,
    plugins: Optional[Any] = None,
    log: Optional[Any] = None,
    log_path: Optional[str] = None,
    event_emitter: Optional[Callable[[str, dict], None]] = None,
    hitl_approver: Optional[Callable[[str, dict, Any], bool]] = None,
    background_engine: Optional[Any] = None,
    sandbox_kind: Optional[str] = None,
    agent_roster: Optional[dict] = None,
    a2a_endpoints: Optional[list[str]] = None,
    use_cache: bool = True,
    profile: Optional[str] = None,
) -> Tuple[Any, Any]:
    """Assemble and return (Harness, EventLog) purely from dynamic runtime/tree configs."""
    from Agents.Agents.AgentConfig import AgentConfig
    from Agents.Agents.Harness import Harness
    from Agents.ContextMgmt.Builder import ContextBuilder
    from Agents.ContextMgmt.HarnessTree import HarnessTree
    from Agents.HITL.Permission import Risk
    from Agents.MCP import register_into_tools
    from Agents.Paths import state_dir
    from Agents.Skills.SkillTools import skills_section
    from Agents.Storage.EventLog import EventLog
    from Agents.Tools.Toolset import coding_tools

    ws_path = Path(workspace).resolve()
    rt = load_runtime_config(ws_path)
    agent_cfg = rt.get("agent") or {}
    eff_profile = profile or str(rt.get("active_profile") or "default")
    resolved_model = (
        model
        if model is not None
        else (
            resolve_voice_model(model_name, workspace=ws_path)
            if eff_profile in ("voice", "voice_agents")
            else resolve_model(model_name, workspace=ws_path, profile=eff_profile)
        )
    )

    tree = HarnessTree(harness_root())
    tree.ensure_layout()
    effective_roster = agent_roster if agent_roster is not None else load_agent_roster(ws_path, profile=eff_profile)
    resolved_endpoints = a2a_endpoints if a2a_endpoints is not None else a2a_endpoints_from_env()

    if config is None:
        config = AgentConfig(
            # Finance: memory is the base Agent/Memory MemoryEngine (PartnerCognitiveMemory subclass),
            # driven once per turn by the finance orchestrator. Enabling the per-harness
            # MemoryBridge as well would write every turn twice, so it stays off here.
            memory=False if eff_profile == "finance" else bool(agent_cfg.get("memory", True)),
            preset=str(agent_cfg.get("preset", "full")),
            max_steps=agent_cfg.get("max_steps"),
            context_budget=int(agent_cfg.get("context_budget", 64000)),
            sandbox=sandbox_kind or str(agent_cfg.get("sandbox", "local")),
            sandbox_image=str(agent_cfg.get("sandbox_image", "python:3.12-slim")),
            allow_delegate=bool(agent_cfg.get("allow_delegate", True)),
            multi_agent=bool(agent_cfg.get("multi_agent", True)),
            background_max_concurrency=int(agent_cfg.get("background_max_concurrency", 4)),
            auto_approve=str(agent_cfg.get("auto_approve", "workspace_write")),
            deny_above=str(agent_cfg.get("deny_above", "dangerous")),
            checkpoint_on_start=False if eff_profile == "finance" else True,
            agent_roster=effective_roster,
            a2a_endpoints=resolved_endpoints or None,
            context_manager="agentic" if eff_profile == "finance" else None,
            tool_policy="partner_safe" if eff_profile == "finance" else "default",
            profile=eff_profile,
        )
    else:
        if not getattr(config, "agent_roster", None):
            config.agent_roster = effective_roster
        if resolved_endpoints and not getattr(config, "a2a_endpoints", None):
            config.a2a_endpoints = resolved_endpoints
        if eff_profile == "finance":
            config.tool_policy = "partner_safe"
            config.profile = "finance"

    if event_emitter is not None:
        config.event_emitter = event_emitter
        def _on_model_stream(kind: str, chunk: str) -> None:
            payload = {"chunk": chunk, "thoughtText": chunk}
            if getattr(_SUBAGENT_STREAM_TLS, "active", False):
                payload["is_subagent"] = True
            event_emitter(
                "thought_block" if kind == "reasoning" else "message_chunk",
                payload,
            )
        resolved_model.on_stream = _on_model_stream

    active_tools = tools if tools is not None else coding_tools(config.preset)
    _rt_cfg = load_runtime_config(ws_path)
    if tools is None and use_cache and (eff_profile != "finance" or bool(_rt_cfg.get("enable_mcp", False))):
        mcp_registry = get_mcp_registry(ws_path)
        if mcp_registry is not None:
            try:
                register_into_tools(mcp_registry, active_tools)
            except Exception:
                pass

    active_plugins = [] if eff_profile == "finance" else (plugins if plugins is not None else discover_plugins(ws_path, use_cache=use_cache))
    active_log = log if log is not None else EventLog(log_path or str(state_dir(ws_path) / "events.jsonl"))

    policy = _build_hitl_policy(
        ws_path,
        hitl_approver,
        auto_approve=getattr(config, "auto_approve", "workspace_write"),
        deny_above=getattr(config, "deny_above", "dangerous"),
    )
    loaded_instructions = tree.load_instructions(profile=eff_profile)
    custom_builder = None
    if eff_profile == "finance":
        custom_builder = ContextBuilder(
            instructions=loaded_instructions or "",
            sections={"skills": skills_section},
        )
    harness = Harness(
        resolved_model,
        ws_path,
        config=config,
        tools=active_tools,
        policy=policy,
        builder=custom_builder,
        log=active_log,
        background_engine=background_engine,
    )
    if loaded_instructions:
        harness.builder.instructions = loaded_instructions
    if eff_profile != "finance":
        try:
            active_plugins.install(harness)
        except Exception:
            pass

    if eff_profile != "finance":
        try:
            from Agents.Tools.DocumentTools import register_document_tools
            from Agents.Tools.EmailTools import register_email_tools
            from Agents.MCP.analytics_viz_mcp_server import register_autoviz

            register_document_tools(harness.tools)
            register_email_tools(harness.tools)
            if "generate_card" not in harness.tools.names:
                register_autoviz(harness.tools)
        except Exception:
            pass

    if hitl_approver is not None:
        from Agents.HITL.AskHuman import register_ask_human_tool

        register_ask_human_tool(harness.tools, lambda req: str(hitl_approver("__ask_human__", req, Risk.READ)))

    if not hasattr(harness, "cognee_memory"):
        try:
            from Agents.Integrations import get_cognee_memory_engine

            harness.cognee_memory = get_cognee_memory_engine(ws_path)
        except Exception:
            harness.cognee_memory = None

    return harness, active_log
