"""AgentBuilder: NL/spec -> validated AgentBlueprint -> runnable agent.

RunnableAgent unifies the three execution modes:
  agentic     -> full Harness via HarnessBuilder.build_harness (+pattern wrapper)
  single_shot -> one model.complete() call
  function    -> deterministic callable (AutomationBuilder.functions registry
                 or dotted import path)
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from Agents.Agents.AgentBuilder import planner, store, wrappers
from Agents.Agents.AgentBuilder.spec import AgentBlueprint, slugify
from Agents.Agents.AgentResult import AgentResult

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.LLM.Model import ModelProvider


def _filtered_tools(blueprint: AgentBlueprint):
    """coding_tools registry filtered to the blueprint's tool whitelist.

    The whitelist is authoritative: tools explicitly listed in the spec are
    added even when the preset (e.g. "minimal") would have excluded them.
    """
    from Agents.Tools.Registry import ToolRegistry
    from Agents.Tools.Toolset import coding_tools

    registry = coding_tools(blueprint.preset)
    if not blueprint.tools:
        return registry
    keep = set(blueprint.tools) | {"update_plan", "HyperflowProgrammer"}
    filtered = ToolRegistry()
    for name in registry.names:
        if name in keep:
            filtered.add(registry[name])
    # pull whitelisted tools that the preset stripped (e.g. http_request
    # under preset="minimal")
    wanted = list(dict.fromkeys(
        list(blueprint.tools) + ["update_plan", "HyperflowProgrammer"]))
    missing = [t for t in wanted if t not in filtered]
    if missing:
        full = coding_tools("full")
        for t in missing:
            if t in full:
                filtered.add(full[t])
    return filtered


def _resolve_function(dotted: str):
    """Resolve 'module.attr' or a registered function name to a callable."""
    try:
        from Agents.Agents.AutomationBuilder.functions import resolve
        return resolve(dotted)
    except Exception:
        pass
    module_name, _, attr = dotted.rpartition(".")
    if not module_name:
        raise ValueError(f"cannot resolve function {dotted!r}")
    module = importlib.import_module(module_name)
    fn = getattr(module, attr, None)
    if not callable(fn):
        raise ValueError(f"{dotted!r} is not callable")
    return fn


class RunnableAgent:
    """Uniform .run(task) -> AgentResult over the three blueprint modes."""

    def __init__(self, blueprint: AgentBlueprint, *,
                 workspace: Path, model: "ModelProvider",
                 harness: "Harness | None" = None,
                 warnings: list[str] | None = None) -> None:
        self.blueprint = blueprint
        self.name = blueprint.name
        self.workspace = Path(workspace).resolve()
        self.model = model
        self.harness = harness
        self.warnings = list(warnings or [])
        self._fn = None
        if blueprint.mode == "function":
            self._fn = _resolve_function(blueprint.function)

    def run(self, task: str) -> AgentResult:
        bp = self.blueprint
        if bp.mode == "single_shot":
            return self._single_shot(task)
        if bp.mode == "function":
            return self._function(task)
        return self._agentic(task)

    # ---------------------------------------------------------- modes

    def _single_shot(self, task: str) -> AgentResult:
        from Agents.LLM.Model import with_retries

        messages = [
            {"role": "system",
             "content": self.blueprint.system_prompt
             or "You are a precise, concise assistant."},
            {"role": "user", "content": task},
        ]
        try:
            resp = with_retries(lambda: self.model.complete(messages, []))
        except Exception as exc:
            return AgentResult(status="failed", text=f"model error: {exc}")
        return AgentResult(status="done", text=(resp.text or "").strip(), steps=1)

    def _function(self, task: str) -> AgentResult:
        try:
            out = self._fn(task, dict(self.blueprint.pattern_params))
        except TypeError:
            try:
                out = self._fn(task)
            except Exception as exc:
                return AgentResult(status="failed",
                                   text=f"function error: {exc}")
        except Exception as exc:
            return AgentResult(status="failed",
                               text=f"function error: {exc}")
        return AgentResult(status="done", text=str(out), steps=0)

    def _agentic(self, task: str) -> AgentResult:
        harness = self.harness
        if harness is None:
            return AgentResult(status="failed", text="no harness configured")
        if self.blueprint.pattern:
            from Agents.Agents.AgentBuilder import pattern_runner
            if pattern_runner.resolve_pattern_key(self.blueprint.pattern):
                return pattern_runner.run_catalog_pattern(
                    harness, self.blueprint, task)
            return wrappers.apply(
                harness, task, self.blueprint.pattern,
                self.blueprint.pattern_params, self.model,
                warnings=self.warnings)
        res = harness.run(task)
        return res if isinstance(res, AgentResult) else AgentResult(
            status="done", text=str(res))


class AgentBuilder:
    """Creates, persists and instantiates AgentBlueprints."""

    def __init__(self, workspace: str | Path,
                 model: "ModelProvider | None" = None,
                 model_name: str | None = None,
                 console=None) -> None:
        self.workspace = Path(workspace).resolve()
        self._model = model
        self._model_name = model_name
        self.console = console
        self.warnings: list[str] = []

    # ---------------------------------------------------------- model

    @property
    def model(self) -> "ModelProvider":
        if self._model is None:
            from Agents.Utils.ModelFactory import resolve_model
            self._model = resolve_model(self._model_name, workspace=self.workspace)
        return self._model

    # ---------------------------------------------------------- create

    def create_from_description(self, description: str) -> AgentBlueprint:
        data = planner.plan_agent_safe(description, self.model,
                                       workspace=self.workspace)
        return self.create_from_spec(data)

    def create_from_spec(self, spec: dict[str, Any] | AgentBlueprint
                         ) -> AgentBlueprint:
        bp = (spec if isinstance(spec, AgentBlueprint)
              else AgentBlueprint.from_dict(spec))
        store.save(bp, self.workspace)
        self._register_roster(bp)
        return bp

    def _register_roster(self, bp: AgentBlueprint) -> None:
        """Upsert a Delegate-compatible entry into .agents/subagents/roster.json."""
        from Agents.Paths import agents_dir

        roster_path = agents_dir(self.workspace) / "subagents" / "roster.json"
        try:
            raw = json.loads(roster_path.read_text(encoding="utf-8")) \
                if roster_path.is_file() else {}
            if not isinstance(raw, dict):
                raw = {}
        except Exception:
            raw = {}
        raw[bp.name] = {
            "role": bp.name,
            "description": bp.description or bp.system_prompt[:160],
            "skills": list(bp.skills),
            "spec": {
                "preset": "full" if bp.allow_edit else bp.preset,
                "max_steps": bp.max_steps,
                "allow_edit": bp.allow_edit,
                "context_budget": 64000,
            },
        }
        roster_path.parent.mkdir(parents=True, exist_ok=True)
        roster_path.write_text(json.dumps(raw, indent=2) + "\n",
                               encoding="utf-8")

    # ---------------------------------------------------------- load

    def load_blueprint(self, name: str) -> AgentBlueprint:
        try:
            return store.load(name, self.workspace)
        except FileNotFoundError:
            pass
        # roster-only entry (registered by hand or older flow)
        from Agents.Utils.RuntimeConfig import load_agent_roster
        entry = load_agent_roster(self.workspace).get(name)
        if isinstance(entry, dict):
            spec = entry.get("spec") if isinstance(entry.get("spec"), dict) else {}
            bp = AgentBlueprint(
                name=name,
                description=str(entry.get("description") or ""),
                mode="agentic",
                preset=str(spec.get("preset") or "minimal"),
                max_steps=spec.get("max_steps"),
                allow_edit=bool(spec.get("allow_edit")),
                skills=[str(s) for s in (entry.get("skills") or [])],
            ).validate()
            return bp
        raise FileNotFoundError(
            f"unknown agent {name!r}; stored: {sorted(store.list_all(self.workspace))}")

    # ---------------------------------------------------------- instantiate

    def instantiate(self, name_or_spec: str | dict[str, Any] | AgentBlueprint,
                    *, workspace: str | Path | None = None,
                    model: "ModelProvider | None" = None,
                    warnings: list[str] | None = None) -> RunnableAgent:
        if isinstance(name_or_spec, AgentBlueprint):
            bp = name_or_spec
        elif isinstance(name_or_spec, dict):
            bp = AgentBlueprint.from_dict(name_or_spec)
        else:
            bp = self.load_blueprint(str(name_or_spec))

        ws = Path(workspace).resolve() if workspace else self.workspace
        mdl = model or self.model
        warn = self.warnings if warnings is None else warnings

        if bp.mode != "agentic":
            return RunnableAgent(bp, workspace=ws, model=mdl, warnings=warn)

        from Agents.Agents.AgentConfig import AgentConfig
        from Agents.HarnessBuilder import build_harness
        from Agents.Paths import state_dir

        from Agents.Paths import agents_dir
        if bp.workspace:
            cand = Path(bp.workspace)
            agent_ws = (cand if cand.is_absolute() else ws / cand).resolve()
        else:
            # built agents are sandboxed: their file/shell tools are rooted at
            # .agents/sandbox/<name> unless the spec explicitly widens it
            agent_ws = (agents_dir(ws) / "sandbox" / bp.name).resolve()
            warn.append(
                f"agent {bp.name!r}: workspace sandboxed to "
                f".agents/sandbox/{bp.name} (set spec.workspace to widen)")
        agent_ws.mkdir(parents=True, exist_ok=True)

        from Agents.Utils.RuntimeConfig import load_runtime_config
        rt_sandbox = str((load_runtime_config(agent_ws).get("agent") or {})
                         .get("sandbox") or "local")

        config = AgentConfig(
            max_steps=bp.max_steps,
            preset=bp.preset,
            memory=bp.memory,
            sandbox=bp.sandbox or rt_sandbox,
            sandbox_image=bp.sandbox_image,
            auto_approve=bp.auto_approve,
            deny_above=bp.deny_above,
            allow_delegate=True,
            background_tasks=False,
            is_subagent=False,
            subagent_id=bp.name,
            subagent_role=bp.description or bp.name,
        )
        # jail built agents to the shared .agents store of the BUILDER
        # workspace — build_harness would otherwise jail to
        # <sandbox>/.agents (a nonexistent dir) and break all file tools
        base_rt = load_runtime_config(self.workspace)
        base_scope = str((base_rt.get("agent") or {})
                         .get("workspace_scope") or "project").lower()
        if base_scope == "agents" and not config.jail_root:
            from Agents.Paths import agents_dir as _agents_dir
            config.jail_root = str(_agents_dir(self.workspace))
        if bp.memory:
            mem_path = (state_dir(agent_ws) / "agents" / bp.name
                        / "agent_memory.json")
            mem_path.parent.mkdir(parents=True, exist_ok=True)
            config.memory_path = str(mem_path)
            config.memory_session_id = bp.name

        harness, _log = build_harness(
            workspace=agent_ws,
            model=mdl,
            config=config,
            tools=_filtered_tools(bp),
            use_cache=False,
        )
        if bp.system_prompt:
            existing = getattr(harness.builder, "instructions", "") or ""
            harness.builder.instructions = (
                existing.rstrip() + "\n\n" + bp.system_prompt.strip())
        if bp.skills:
            warn.append(
                f"agent {bp.name!r}: skills {bp.skills} are advisory; "
                "the agent should call load_skill(name) itself")

        unknown = [t for t in (bp.tools or [])
                   if t not in _filtered_tools(bp).names]
        if unknown:
            warn.append(
                f"agent {bp.name!r}: unknown/unavailable tools ignored: "
                f"{unknown}")

        return RunnableAgent(bp, workspace=agent_ws, model=mdl,
                             harness=harness, warnings=warn)

    # ---------------------------------------------------------- run

    def run(self, name: str, task: str, **kwargs) -> AgentResult:
        agent = self.instantiate(name, **kwargs)
        return agent.run(task)
