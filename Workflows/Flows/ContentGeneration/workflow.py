"""ContentGeneration flow — marketing copy, emails, social posts.

Graph: brief -> generate -> review -> [human approve?] -> publish
"""
from __future__ import annotations

from Workflows.Core import WorkflowBuilder
from Workflows.Registry import WorkflowSpec


def build() -> WorkflowBuilder:
    """Fluent graph construction for this flow."""
    return (
        WorkflowBuilder("content-generation", name="Content Generation")
        .agent("brief", agent="content-brief")
        .agent("generate", agent="content-writer")
        .agent("review", agent="content-reviewer")
        .condition("needs_approval",
                   when=lambda s: s.vars.get("require_approval", True),
                   then="approve", otherwise="publish")
        .human("approve", prompt="Approve this content for publishing?")
        .tool("publish", "publish_content",
              args_from={"content": "content"})
        .edge("brief", "generate")
        .edge("generate", "review")
        .edge("review", "needs_approval")
        .edge("approve", "publish")
        .edge("publish", "__end__")
    )


WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="content-generation",
    name="Content Generation",
    builder=build,
    prompt_refs=["content-writer-system", "brand-voice"],
    triggers=["write_email", "social_post", "ad_copy", "blog"],
    priority=5,
    description="Generates and optionally approves marketing content.",
    tags=["content", "marketing"],
)
