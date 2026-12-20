"""<WorkflowName> — one-line description of what this flow does.

Graph: <start node> -> <middle nodes> -> <end node>
"""
from __future__ import annotations

from Workflows.Core import WorkflowBuilder
from Workflows.Registry import WorkflowSpec


def build() -> WorkflowBuilder:
    """Fluent graph construction for this flow.

    Node kinds: agent | tool | transform | subworkflow | parallel |
                human | condition
    """
    return (
        WorkflowBuilder("<workflow-id>", name="<Display Name>")
        # .agent("start", agent="<agent-key>")
        # .tool("step", "<tool-key>", args_from={...})
        # .human("approve", prompt="...")
        # .condition("check", when=lambda s: ..., then="a", otherwise="b")
        # .edge("start", "step")
        # .edge("step", "__end__")
    )


# Registered automatically by Workflows.Registry.loader.load_flows()
WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="<workflow-id>",          # unique, kebab-case
    name="<Display Name>",
    builder=build,
    prompt_refs=["<prompt-registry-key>"],  # Agents/Prompts keys
    triggers=["<intent-1>", "<intent-2>"],  # what user intents route here
    priority=0,                            # higher wins on tie
    description="<one line, shown in agent context>",
    tags=["<tag1>", "<tag2>"],
)
