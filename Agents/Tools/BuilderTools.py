"""Agent-facing tools for AgentBuilder / AutomationBuilder.

Registered onto the Harness tool registry (see Tools.Vended) so the agent
can spawn reusable agents and automations at runtime:

  build_agent / run_agent / list_agents
  build_automation / run_automation / list_automations / schedule_automation

All builders share the running Harness's model and workspace; agentic
nodes/workers go through the normal Harness path (tools, HITL, sandbox).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

_MAX_TEXT = 6000
_SCHEDULERS: dict[str, Any] = {}
_AGENT_CACHE: dict[tuple, Any] = {}
_AGENT_CACHE_MAX = 20


def _clip(text: str, n: int = _MAX_TEXT) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[:n] + "\n…[truncated]"


def _agent_builder(agent):
    from Agents.Agents.AgentBuilder import AgentBuilder
    return AgentBuilder(Path(agent.workspace).resolve(), model=agent.model)


def _automation_builder(agent):
    from Agents.Agents.AutomationBuilder import AutomationBuilder
    return AutomationBuilder(Path(agent.workspace).resolve(),
                             model=agent.model)


def _get_agent(agent_builder, name: str):
    """Instantiate once per (workspace, name, spec) — reuse across calls."""
    bp = agent_builder.load_blueprint(name)
    key = (str(agent_builder.workspace), name,
           json.dumps(bp.to_dict(), sort_keys=True))
    runnable = _AGENT_CACHE.get(key)
    if runnable is None:
        runnable = agent_builder.instantiate(bp)
        if len(_AGENT_CACHE) >= _AGENT_CACHE_MAX:
            _AGENT_CACHE.pop(next(iter(_AGENT_CACHE)))
        _AGENT_CACHE[key] = runnable
    return runnable


def _scheduler(agent):
    """Lazy per-workspace AutomationScheduler singleton (daemon thread)."""
    from Agents.Agents.AutomationBuilder import AutomationScheduler
    key = str(Path(agent.workspace).resolve())
    sched = _SCHEDULERS.get(key)
    if sched is None:
        sched = AutomationScheduler(key, model=agent.model, tick_s=30.0)
        _SCHEDULERS[key] = sched
    return sched


def _spec_summary(bp) -> str:
    lines = [
        f"agent: {bp.name}",
        f"mode: {bp.mode}  preset: {bp.preset}",
    ]
    if bp.description:
        lines.append(f"description: {bp.description[:200]}")
    if bp.pattern:
        lines.append(f"pattern: {bp.pattern}  params: {bp.pattern_params}")
    if bp.tools:
        lines.append(f"tools: {', '.join(bp.tools)}")
    if bp.system_prompt:
        lines.append(f"prompt: {bp.system_prompt[:200]}")
    return "\n".join(lines)


def _workflow_summary(spec) -> str:
    lines = [f"automation: {spec.name}",
             f"nodes: {len(spec.nodes)}  edges: {len(spec.edges)}"]
    for n in spec.nodes:
        lines.append(f"  - {n.id} [{n.type}] {n.task[:80]}")
    if spec.output:
        lines.append(f"output node: {spec.output}")
    sched = spec.schedule or {}
    if sched.get("enabled"):
        lines.append(f"schedule: every {sched.get('interval_seconds')}s")
    return "\n".join(lines)


def register_builder_tools(registry, agent, **kwargs) -> None:
    """Register build_agent/run_agent/build_automation/... tools."""
    ws = Path(agent.workspace).resolve()

    def build_agent(description: str) -> ToolOutput:
        """Build and persist a reusable Harness-native agent spec from NL.

        NOTE: for visual canvas workflows in AgentDashboard use build_workflow
        instead — this creates .agents/agents/ spec files, not canvas nodes.

        The planner produces a validated AgentSpec (name, mode, preset,
        tools, pattern, memory, sandbox, HITL) saved under .agents/agents/.
        Use run_agent afterwards to execute it.

        Args:
            description: What the agent should do, e.g. "watch amazon.in
                prices and alert me".
        """
        try:
            bp = _agent_builder(agent).create_from_description(description)
        except Exception as exc:
            return ToolOutput(f"build_agent failed: {exc}", is_error=True)
        return ToolOutput(
            _spec_summary(bp)
            + f"\nsaved: .agents/agents/{bp.name}/spec.json\n"
            + f"next: run_agent(name='{bp.name}', task='<what it should do>')")

    def run_agent(name: str, task: str) -> ToolOutput:
        """Run a persisted agent by name on a task.

        Args:
            name: Agent name from list_agents / build_agent.
            task: The task/input for this run.
        """
        try:
            ab = _agent_builder(agent)
            runnable = _get_agent(ab, name)
            result = runnable.run(task)
        except Exception as exc:
            return ToolOutput(f"run_agent failed: {exc}", is_error=True)
        out = [f"agent: {name}",
               f"status: {result.status}",
               f"steps: {result.steps}",
               _clip(result.text)]
        warns = getattr(runnable, "warnings", None) or []
        text = result.text or ""
        if "<|tool_call>" in text or "call:" in text[:200]:
            warns = warns + [
                "output looks like a raw tool-call, not a final answer — "
                "the agent may lack the tools it needs; check its spec "
                "(mode/tools) or rebuild with build_agent"]
        if warns:
            out.append("warnings: " + "; ".join(warns))
        return ToolOutput("\n".join(out))

    def list_agents() -> ToolOutput:
        """List persisted agent blueprints (.agents/agents)."""
        from Agents.Agents.AgentBuilder import list_blueprints
        specs = list_blueprints(ws)
        if not specs:
            return ToolOutput("(no agents built yet)")
        lines = []
        for name, bp in sorted(specs.items()):
            lines.append(f"- {name} [{bp.mode}/{bp.preset}]"
                         + (f" pattern={bp.pattern}" if bp.pattern else "")
                         + (f" — {bp.description[:80]}" if bp.description else ""))
        return ToolOutput("\n".join(lines))

    def build_automation(description: str) -> ToolOutput:
        """Build and persist a Harness-native automation spec from NL.

        NOTE: for visual canvas workflows in AgentDashboard use build_workflow
        instead — this creates .agents/automations/ files, not canvas nodes.

        Nodes may be agentic (Harness), llm (single-shot) or function
        (deterministic); edges support sequential, conditional and parallel
        execution. Saved under .agents/automations/.

        Args:
            description: The workflow to automate.
        """
        try:
            spec = _automation_builder(agent).create_from_description(description)
        except Exception as exc:
            return ToolOutput(f"build_automation failed: {exc}", is_error=True)
        return ToolOutput(_workflow_summary(spec))

    def run_automation(name: str, input_text: str = "") -> ToolOutput:
        """Run a persisted automation by name.

        Args:
            name: Automation name from list_automations / build_automation.
            input_text: Optional input/context for the workflow.
        """
        try:
            result = _automation_builder(agent).run(name, input_text or "")
        except Exception as exc:
            return ToolOutput(f"run_automation failed: {exc}", is_error=True)
        out = [f"status: {result.status}",
               f"elapsed: {result.elapsed_s}s"]
        if result.node_statuses:
            out.append("nodes: " + ", ".join(
                f"{n}={s}" for n, s in result.node_statuses.items()))
        if result.output:
            out.append("output:\n" + _clip(result.output))
        if result.error:
            out.append(f"error: {result.error}")
        return ToolOutput("\n".join(out))

    def list_automations() -> ToolOutput:
        """List persisted automations (.agents/automations)."""
        from Agents.Agents.AutomationBuilder import list_workflows
        specs = list_workflows(ws)
        if not specs:
            return ToolOutput("(no automations built yet)")
        return ToolOutput("\n".join(
            _workflow_summary(spec) for spec in specs.values()))

    def schedule_automation(name: str, interval_seconds: int = 0,
                            enabled: bool = True) -> ToolOutput:
        """Enable/disable interval scheduling for an automation.

        Starts the background scheduler daemon on first use; the automation
        re-runs every interval_seconds while enabled.

        Args:
            name: Automation name.
            interval_seconds: Seconds between runs (required when enabling).
            enabled: true to schedule, false to disable.
        """
        from Agents.Agents.AutomationBuilder import store as auto_store
        try:
            spec = auto_store.load(name, ws)
        except Exception as exc:
            return ToolOutput(f"schedule_automation failed: {exc}",
                              is_error=True)
        spec.schedule = {"enabled": bool(enabled),
                         "interval_seconds": int(interval_seconds or 0)}
        spec.validate()
        auto_store.save(spec, ws)
        sched = _scheduler(agent)
        if enabled:
            sched.start()
        return ToolOutput(
            f"automation {name!r}: schedule "
            f"{'enabled every ' + str(interval_seconds) + 's' if enabled else 'disabled'}"
            f" (scheduler {'running' if sched.running else 'stopped'})")

    registry.register(build_agent, name="build_agent",
                      risk=Risk.WORKSPACE_WRITE)
    registry.register(run_agent, name="run_agent",
                      risk=Risk.WORKSPACE_WRITE)
    registry.register(list_agents, name="list_agents", risk=Risk.READ)
    registry.register(build_automation, name="build_automation",
                      risk=Risk.WORKSPACE_WRITE)
    registry.register(run_automation, name="run_automation",
                      risk=Risk.WORKSPACE_WRITE)
    registry.register(list_automations, name="list_automations",
                      risk=Risk.READ)
    registry.register(schedule_automation, name="schedule_automation",
                      risk=Risk.WORKSPACE_WRITE)
