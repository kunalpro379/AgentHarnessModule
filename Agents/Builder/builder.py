"""AgentVerseBuilder — one configurable builder for the whole agent.

Fluent API over `AgentVerseConfig`:

    from Agents.Builder import AgentVerseBuilder

    agent = (
        AgentVerseBuilder()
        .named("support-bot")
        .goal("Answer order questions and escalate refunds")
        .workspace("./project")
        .with_model("gpt-4o")
        .with_tools(preset="coding", mcp_servers=[...])
        .with_memory(backend="engine")
        .with_workers(max_concurrency=8)
        .with_subagents([SubAgentSpec(id="researcher", role="research"), ...])
        .with_patterns(["react", "orchestrator_workers"])
        .with_hitl(auto_approve="workspace_write")
        .with_swarm(yaml_path="swarm.yaml")   # or auto-generated
        .with_workflows(ids=["order-support"])
        .build()
    )

`build()` returns an `AgentVerseInstance` holding the running harness,
event log, resolved roster/patterns and (if enabled) the swarm run id.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .config import (
    AgentVerseConfig,
    ContextConfig,
    HITLConfig,
    LLMConfig,
    McpServerSpec,
    MemoryConfig,
    OrchestrationConfig,
    PatternConfig,
    SubAgentSpec,
    SwarmSpec,
    ToolConfig,
    WorkflowBinding,
    WorkerConfig,
)
from . import patterns as pattern_catalog
from . import subagents as subagent_roster
from . import swarm as swarm_bridge


@dataclass
class AgentVerseInstance:
    """What `build()` hands back — the assembled, running agent."""

    config: AgentVerseConfig
    workspace: Path
    harness: Any = None
    event_log: Any = None
    agent_config: Any = None
    roster: dict[str, dict] = field(default_factory=dict)
    patterns: dict[str, Any] = field(default_factory=dict)
    pattern_names: list[str] = field(default_factory=list)
    swarm: dict[str, Any] | None = None
    workflow_context: str = ""

    def run(self, task: str | None = None) -> Any:
        """Convenience: run the harness on a task (API depends on harness)."""
        if self.harness is None:
            raise RuntimeError("instance was built with build_harness=False")
        return self.harness.run(task) if task else self.harness


class AgentVerseBuilder:
    """Fluent, fully-configurable agent builder."""

    def __init__(self, config: AgentVerseConfig | dict | str | None = None):
        if isinstance(config, str):  # a path to an agentverse YAML
            config = AgentVerseConfig.from_yaml(config)
        self.config = (
            config if isinstance(config, AgentVerseConfig)
            else AgentVerseConfig.from_dict(config) if config
            else AgentVerseConfig()
        )
        self._approver: Callable[[str, dict, Any], bool] | None = None
        self._build_harness_flag = True

    # ---------------------------------------------------------- fluent API

    def named(self, name: str) -> "AgentVerseBuilder":
        self.config.name = name
        return self

    def goal(self, goal: str, system_prompt: str = "") -> "AgentVerseBuilder":
        self.config.goal = goal
        if system_prompt:
            self.config.system_prompt = system_prompt
        return self

    def workspace(self, path: str) -> "AgentVerseBuilder":
        self.config.workspace = path
        return self

    def with_model(self, model: str | None = None, **llm: Any) -> "AgentVerseBuilder":
        self.config.llm = LLMConfig(model=model, **{k: v for k, v in llm.items() if v is not None})
        return self

    def with_tools(self, preset: str | None = None, include=None, exclude=None,
                   mcp_servers=None, policy: str | None = None) -> "AgentVerseBuilder":
        t = self.config.tools
        if preset:
            t.preset = preset
        if include is not None:
            t.include = list(include)
        if exclude is not None:
            t.exclude = list(exclude)
        if mcp_servers is not None:
            t.mcp_servers = [s if isinstance(s, McpServerSpec) else McpServerSpec(**s) for s in mcp_servers]
        if policy:
            t.policy = policy
        return self

    def with_memory(self, enabled: bool = True, backend: str = "engine", **kw: Any) -> "AgentVerseBuilder":
        self.config.memory = MemoryConfig(enabled=enabled, backend=backend, **kw)
        return self

    def with_context(self, budget: int | None = None, manager: str | None = None, **kw: Any) -> "AgentVerseBuilder":
        c = self.config.context
        if budget is not None:
            c.budget = budget
        if manager is not None:
            c.manager = manager
        for k, v in kw.items():
            if hasattr(c, k):
                setattr(c, k, v)
        return self

    def with_workers(self, enabled: bool = True, **kw: Any) -> "AgentVerseBuilder":
        w = self.config.workers
        w.enabled = enabled
        for k, v in kw.items():
            if hasattr(w, k):
                setattr(w, k, v)
        return self

    def with_subagents(self, specs: list[SubAgentSpec | dict]) -> "AgentVerseBuilder":
        self.config.subagents = [
            s if isinstance(s, SubAgentSpec) else SubAgentSpec(**s) for s in specs
        ]
        return self

    def add_subagent(self, **kw: Any) -> "AgentVerseBuilder":
        self.config.subagents.append(SubAgentSpec(**kw))
        return self

    def with_swarm(self, enabled: bool = True, **swarm: Any) -> "AgentVerseBuilder":
        s = self.config.swarm
        s.enabled = enabled
        for k, v in swarm.items():
            if hasattr(s, k):
                setattr(s, k, v)
        return self

    def with_patterns(self, mode: str = "selected", names: list[str] | None = None,
                      options: dict | None = None) -> "AgentVerseBuilder":
        self.config.patterns = PatternConfig(mode=mode, names=names or [], options=options or {})
        return self

    def with_hitl(self, enabled: bool = True, approver: Callable | None = None, **kw: Any) -> "AgentVerseBuilder":
        self.config.hitl = HITLConfig(enabled=enabled, **{k: v for k, v in kw.items() if v is not None})
        self._approver = approver
        return self

    def with_orchestration(self, **kw: Any) -> "AgentVerseBuilder":
        o = self.config.orchestration
        for k, v in kw.items():
            if hasattr(o, k):
                setattr(o, k, v)
        return self

    def with_workflows(self, ids: list[str] | None = None, auto_match: bool = True) -> "AgentVerseBuilder":
        self.config.workflows = WorkflowBinding(ids=ids or [], auto_match=auto_match)
        return self

    def with_observability(self, tracing: bool = True, log_path: str | None = None,
                           event_stream: bool = False) -> "AgentVerseBuilder":
        self.config.observability.tracing = tracing
        self.config.observability.log_path = log_path
        self.config.observability.event_stream = event_stream
        return self

    def without_harness(self) -> "AgentVerseBuilder":
        """Build config/roster/patterns only — don't start the harness."""
        self._build_harness_flag = False
        return self

    # ------------------------------------------------------------- build

    def build(self) -> AgentVerseInstance:
        cfg = self.config
        ws = Path(cfg.workspace).resolve()

        roster = subagent_roster.to_roster(cfg.subagents)
        pattern_names = pattern_catalog.resolve_selection(
            cfg.patterns.mode, cfg.patterns.names)
        resolved_patterns = pattern_catalog.resolve(pattern_names) if pattern_names else {}

        swarm_result = None
        if cfg.swarm.enabled:
            swarm_result = swarm_bridge.launch(cfg.swarm, cfg.subagents, ws)

        workflow_ctx = self._workflow_context()

        instance = AgentVerseInstance(
            config=cfg, workspace=ws, roster=roster,
            patterns=resolved_patterns, pattern_names=pattern_names,
            swarm=swarm_result, workflow_context=workflow_ctx,
        )
        if self._build_harness_flag:
            instance.harness, instance.event_log, instance.agent_config = self._assemble(instance)
            if instance.harness is not None and (swarm_result or {}).get("mode") == "in_process":
                swarm_bridge.register_team_swarm_tool(instance.harness, swarm_result)
            if instance.harness is not None:
                try:
                    from Agents.SelfImproving.factory import register_self_creating_tools
                    uid = str(cfg.memory.session_id or "default").removeprefix("user-")
                    register_self_creating_tools(instance.harness, user_id=uid)
                except Exception:
                    pass
                try:
                    from Agents.Tools.ApiConnectors import register_connector_tools
                    register_connector_tools(instance.harness)
                except Exception:
                    pass
                try:
                    from Agents.Prompts.PromptLoader import register_prompt_loader_tools
                    register_prompt_loader_tools(instance.harness)
                except Exception:
                    pass
                try:
                    from Agents.Skills.SkillLoader import register_skill_loader_tools
                    register_skill_loader_tools(instance.harness)
                except Exception:
                    pass
                try:
                    from Agents.Tools.BrowserTool import register_agent_browser_tool
                    register_agent_browser_tool(instance.harness)
                except Exception:
                    pass
                try:
                    from Workflows.Core.adapters import attach_flow_plugins
                    uid = str(cfg.memory.session_id or "default").removeprefix("user-")
                    attach_flow_plugins(
                        instance.harness,
                        workflow_ids=cfg.workflows.ids or None,
                        runtime_context={
                            "user_id": uid,
                            "memory_path": str(cfg.memory.path or ""),
                            "workspace": str(ws),
                        },
                    )
                except Exception:
                    pass
        return instance

    # ----------------------------------------------------------- internals

    def _workflow_context(self) -> str:
        """Return the registered workflow catalog selected for this agent."""
        binding = self.config.workflows
        if not binding.ids and not binding.auto_match:
            return ""
        try:
            from Workflows.Registry.loader import load_flows
            from Workflows.Registry.workflow_registry import WorkflowRegistry
        except Exception:
            return ""
        registry = WorkflowRegistry()
        load_flows(registry)
        available = {spec.workflow_id: spec for spec in registry.list()}
        unknown = sorted(set(binding.ids) - set(available))
        if unknown:
            raise ValueError(f"unknown workflow id(s): {', '.join(unknown)}")
        selected = (
            [available[workflow_id] for workflow_id in binding.ids]
            if binding.ids
            else registry.list()
        )
        if not selected:
            return ""
        lines = [
            "Registered workflows (choose the best match for the user's request and "
            "execute it through the current agent harness using its available tools):"
        ]
        for spec in selected:
            triggers = ", ".join(spec.triggers) or "general"
            lines.append(f"- {spec.workflow_id}: {spec.description} Triggers: {triggers}.")
        return "\n".join(lines)

    def _assemble(self, instance: AgentVerseInstance):
        """Wire config -> Agents.Agents.AgentConfig -> HarnessBuilder.build_harness."""
        from Agents.Agents.AgentConfig import AgentConfig
        from Agents.HarnessBuilder import build_harness
        from Agents.Env import load_env
        from Agents.Utils.ModelFactory import resolve_model
        from Agents.Utils.RuntimeConfig import a2a_endpoints_from_env

        load_env()

        cfg = self.config
        ws = instance.workspace
        llm, orch, ctx, mem, work = cfg.llm, cfg.orchestration, cfg.context, cfg.memory, cfg.workers

        agent_cfg = AgentConfig(
            preset=orch.preset,
            max_steps=ctx.max_steps,
            context_budget=ctx.budget,
            compact_to=ctx.compact_to,
            keep_recent_turns=ctx.keep_recent_turns,
            memory=mem.enabled and mem.backend != "none",
            memory_path=mem.path or None,
            memory_session_id=mem.session_id or None,
            multi_agent=orch.multi_agent,
            allow_delegate=orch.allow_delegate,
            agent_roster=instance.roster or None,
            a2a_endpoints=orch.a2a_endpoints or a2a_endpoints_from_env() or None,
            background_max_concurrency=work.max_concurrency if work.enabled else 0,
            background_timeout=work.timeout if work.timeout is not None else float("inf"),
            background_wait_for_completion=work.wait_for_completion,
            background_wait_timeout=work.wait_timeout,
            background_max_depth=work.max_depth,
            background_agent_max_steps=work.agent_max_steps,
            sandbox=orch.sandbox or None,
            sandbox_image=orch.sandbox_image,
            auto_approve=cfg.hitl.auto_approve if cfg.hitl.enabled else "workspace_write",
            deny_above=cfg.hitl.deny_above,
            checkpoint_on_start=orch.checkpoint_on_start,
            tool_policy=cfg.tools.policy,
            profile=orch.profile,
            tools_config={
                "preset": cfg.tools.preset,
                "include": cfg.tools.include,
                "exclude": cfg.tools.exclude,
                "mcp_servers": [s.model_dump() for s in cfg.tools.mcp_servers],
            } or None,
        )
        agent_cfg.system_prompt = "\n\n".join(
            part for part in (
                cfg.system_prompt or cfg.goal,
                instance.workflow_context,
                (
                    "Platform capabilities available directly as tools: "
                    "browser automation via `agent_browser` (Vercel agent-browser CLI — open, snapshot -i, click, fill, screenshot, close), "
                    "lazy prompt discovery via `search_prompts` / `load_prompt`, "
                    "lazy skill discovery via `search_skills` / `load_skill`, "
                    "dynamic multi-agent swarms via `spawn_dynamic_swarm` (12 architectures) and `run_team_swarm`, "
                    "and self-creating/self-improving agents via `create_agent` / `improve_agent`. "
                    "For logins, OTPs, payments, or final purchase confirmations, pause and ask the user to complete/confirm that step."
                ),
            ) if part
        )

        import os

        provider_map = {
            "openai": "openai",
            "openrouter": "openai",
            "local": "huggingface",
            "huggingface": "huggingface",
            "nemotron": "nemotron",
            "nvidia": "nvidia",
            "azure": "azure",
        }
        prov = llm.provider
        resolved_model_name = llm.model
        if prov == "auto":
            hint = (llm.model or "").lower()
            if hint.startswith(("nvidia/", "nemotron")) or "nemotron" in hint:
                prov = "nemotron" if os.environ.get("NVIDIA_API_KEY") else ""
            elif hint.startswith(("gpt-", "o1", "o3", "o4", "chatgpt")):
                if os.environ.get("OPENAI_API_KEY"):
                    prov = "openai"
                elif os.environ.get("NVIDIA_API_KEY"):
                    import sys
                    fallback_nv = os.environ.get("NEMOTRON_MODEL") or "nvidia/nemotron-3.5-lightning-30b-a3b"
                    print(
                        f"warning: OPENAI_API_KEY not set for model {llm.model!r}; "
                        f"falling back to NVIDIA Nemotron ({fallback_nv}).",
                        file=sys.stderr,
                    )
                    prov = "nemotron"
                    resolved_model_name = fallback_nv
                else:
                    prov = ""
            elif os.environ.get("OPENAI_API_KEY"):
                prov = "openai"
            elif os.environ.get("NVIDIA_API_KEY"):
                prov = "nemotron"
            elif os.environ.get("ANTHROPIC_API_KEY"):
                prov = "anthropic"
            else:
                prov = ""
        mapped_provider = provider_map.get(prov)
        if resolved_model_name and prov == "":
            import sys
            print(f"warning: llm.provider=auto could not pick a provider for model "
                  f"{resolved_model_name!r} -- no matching API key in .env "
                  f"(OPENAI_API_KEY / NVIDIA_API_KEY). Falling back to runtime default.",
                  file=sys.stderr)
        api_key = os.environ.get(llm.api_key_env) if llm.api_key_env else None
        base_url = llm.base_url
        if prov == "openrouter" and not base_url:
            base_url = "https://openrouter.ai/api/v1"
            api_key = api_key or os.environ.get("OPENROUTER_API_KEY")

        model = (
            resolve_model(
                resolved_model_name, workspace=ws, profile=orch.profile,
                provider=mapped_provider, base_url=base_url, api_key=api_key,
                max_tokens=llm.max_tokens, temperature=llm.temperature,
            )
            if resolved_model_name else None
        )
        hitl_approver = self._approver if cfg.hitl.enabled else None

        harness, event_log = build_harness(
            workspace=ws,
            model=model,
            model_name=llm.model,
            config=agent_cfg,
            tools=None,
            plugins=None,
            log_path=cfg.observability.log_path,
            event_emitter=(lambda e, d: None) if cfg.observability.event_stream else None,
            hitl_approver=hitl_approver,
            sandbox_kind=orch.sandbox or None,
            agent_roster=instance.roster or None,
            a2a_endpoints=orch.a2a_endpoints or None,
            profile=orch.profile or None,
        )
        return harness, event_log, agent_cfg
