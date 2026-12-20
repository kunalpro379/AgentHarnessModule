from __future__ import annotations

from typing import Any

from Agents.Agents.DesignPatterns._base import PatternResult
from Agents.Agents.DesignPatterns.cognitive import (
    PlannerExecutor,
    QueryDecomposer,
    ReActAgent,
    ReflexAgent,
    ReflectionAgent,
    TreeSearchPlanner,
)
from Agents.Agents.DesignPatterns.collaborative import (
    ChainPipeline,
    DebatePanel,
    IntentRouter,
    OrchestratorWorkers,
    ParallelRunner,
)
from Agents.Agents.DesignPatterns.operational import (
    DurableRunner,
    EventTriggerBus,
    GuardrailPipeline,
    HumanGate,
    ImprovementLoop,
    ModelRouter,
    VerificationLoop,
)
from Agents.Agents.DesignPatterns.structural import (
    AugmentedLLM,
    CodeActionAgent,
    ContextBudget,
    TieredMemory,
    ToolSelector,
)

PATTERN_CATALOG: dict[str, type] = {
    "A1_reflex_agent": ReflexAgent,
    "A2_react": ReActAgent,
    "A3_planner_executor": PlannerExecutor,
    "A4_query_decomposition": QueryDecomposer,
    "A5_reflection": ReflectionAgent,
    "A6_tree_search": TreeSearchPlanner,
    "B1_augmented_llm": AugmentedLLM,
    "B3_tool_selection": ToolSelector,
    "B4_code_action": CodeActionAgent,
    "B5_context_budget": ContextBudget,
    "B6_tiered_memory": TieredMemory,
    "C1_chaining": ChainPipeline,
    "C2_routing": IntentRouter,
    "C3_parallelization": ParallelRunner,
    "C4_orchestrator_workers": OrchestratorWorkers,
    "C6_debate": DebatePanel,
    "D1_verification_loop": VerificationLoop,
    "D2_guardrails": GuardrailPipeline,
    "D3_human_checkpoint": HumanGate,
    "D4_event_triggers": EventTriggerBus,
    "D5_durable_execution": DurableRunner,
    "D6_improvement_loop": ImprovementLoop,
    "D7_model_routing": ModelRouter,
}


def get_pattern(name: str) -> type:
    key = name.strip().lower()
    for k, cls in PATTERN_CATALOG.items():
        if k.lower() == key or k.split("_", 1)[-1] == key:
            return cls
    raise KeyError(f"unknown design pattern {name!r}; available: {sorted(PATTERN_CATALOG)}")


__all__ = ["PATTERN_CATALOG", "PatternResult", "get_pattern"] + list(PATTERN_CATALOG.values())
