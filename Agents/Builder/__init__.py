"""Unified, fully-configurable agent builder.

Everything — model, tools, memory, context, workers, subagents, swarm,
design patterns, HITL, workflows, observability — is one config object:

    from Agents.Builder import AgentVerseBuilder, AgentVerseConfig
    from Agents.Builder.config import SubAgentSpec

    agent = AgentVerseBuilder(AgentVerseConfig.from_dict({...})).build()

or fluently:

    agent = (AgentVerseBuilder().goal("...").workspace(".")
             .with_model("gpt-4o").with_subagents([...]).build())
"""
from Agents.Builder.builder import AgentVerseBuilder, AgentVerseInstance
from Agents.Builder.config import AgentVerseConfig
from Agents.Builder.patterns import list_patterns

__all__ = [
    "AgentVerseBuilder",
    "AgentVerseConfig",
    "AgentVerseInstance",
    "list_patterns",
]
