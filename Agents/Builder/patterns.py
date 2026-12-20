"""Design-pattern catalog — every pattern the framework ships, by name.

Patterns live under `Agents.Agents.DesignPatterns.<group>.<module>`:

    cognitive/      planner_executor, query_decomposition, react, reflection,
                    reflex, tree_search
    collaborative/  chaining, debate, orchestrator_workers, parallelization, routing
    operational/    durable_execution, event_triggers, guardrails,
                    human_checkpoint, improvement_loop, model_routing,
                    verification_loop
    structural/     augmented_llm, code_action, context_engineering,
                    tiered_memory, tool_selection
    extended/       context, memory, modes
"""
from __future__ import annotations

import importlib
from typing import Any

CATALOG: dict[str, str] = {
    # cognitive
    "planner_executor": "Agents.Agents.DesignPatterns.cognitive.planner_executor",
    "query_decomposition": "Agents.Agents.DesignPatterns.cognitive.query_decomposition",
    "react": "Agents.Agents.DesignPatterns.cognitive.react",
    "reflection": "Agents.Agents.DesignPatterns.cognitive.reflection",
    "reflex": "Agents.Agents.DesignPatterns.cognitive.reflex",
    "tree_search": "Agents.Agents.DesignPatterns.cognitive.tree_search",
    # collaborative
    "chaining": "Agents.Agents.DesignPatterns.collaborative.chaining",
    "debate": "Agents.Agents.DesignPatterns.collaborative.debate",
    "orchestrator_workers": "Agents.Agents.DesignPatterns.collaborative.orchestrator_workers",
    "parallelization": "Agents.Agents.DesignPatterns.collaborative.parallelization",
    "routing": "Agents.Agents.DesignPatterns.collaborative.routing",
    # operational
    "durable_execution": "Agents.Agents.DesignPatterns.operational.durable_execution",
    "event_triggers": "Agents.Agents.DesignPatterns.operational.event_triggers",
    "guardrails": "Agents.Agents.DesignPatterns.operational.guardrails",
    "human_checkpoint": "Agents.Agents.DesignPatterns.operational.human_checkpoint",
    "improvement_loop": "Agents.Agents.DesignPatterns.operational.improvement_loop",
    "model_routing": "Agents.Agents.DesignPatterns.operational.model_routing",
    "verification_loop": "Agents.Agents.DesignPatterns.operational.verification_loop",
    # structural
    "augmented_llm": "Agents.Agents.DesignPatterns.structural.augmented_llm",
    "code_action": "Agents.Agents.DesignPatterns.structural.code_action",
    "context_engineering": "Agents.Agents.DesignPatterns.structural.context_engineering",
    "tiered_memory": "Agents.Agents.DesignPatterns.structural.tiered_memory",
    "tool_selection": "Agents.Agents.DesignPatterns.structural.tool_selection",
    # extended
    "extended_context": "Agents.Agents.DesignPatterns.extended.context",
    "extended_memory": "Agents.Agents.DesignPatterns.extended.memory",
    "extended_modes": "Agents.Agents.DesignPatterns.extended.modes",
}

GROUPS = ("cognitive", "collaborative", "operational", "structural", "extended")


def list_patterns() -> dict[str, list[str]]:
    """{group: [pattern names]} — the catalog, grouped."""
    out: dict[str, list[str]] = {g: [] for g in GROUPS}
    for name, path in CATALOG.items():
        group = path.split(".")[-2]
        out.setdefault(group, []).append(name)
    return out


def resolve(names: list[str]) -> dict[str, Any]:
    """Import each named pattern module -> {name: module}.

    Raises KeyError for unknown names, ImportError propagates for broken ones.
    """
    resolved = {}
    for name in names:
        path = CATALOG.get(name)
        if path is None:
            raise KeyError(f"unknown design pattern '{name}' (known: {', '.join(sorted(CATALOG))})")
        resolved[name] = importlib.import_module(path)
    return resolved


def resolve_selection(mode: str, names: list[str]) -> list[str]:
    """PatternConfig -> concrete name list."""
    if mode == "all":
        return sorted(CATALOG)
    if mode == "none":
        return []
    return list(names)
