"""OrderSupport flow — order status, refunds, tracking, escalations.

Graph: triage -> lookup_order -> [refund? -> human approve] -> resolve
"""
from __future__ import annotations

from Workflows.Core import WorkflowBuilder
from Workflows.Registry import WorkflowSpec


def build() -> WorkflowBuilder:
    """Fluent graph construction for this flow."""
    return (
        WorkflowBuilder("order-support", name="Order Support")
        .agent("triage", agent="order-triage")
        .tool("lookup_order", "lookup_order",
              args_from={"order_id": "order_id"})
        .condition("needs_refund",
                   when=lambda s: s.vars.get("intent") == "refund",
                   then="approve_refund", otherwise="resolve")
        .human("approve_refund", prompt="Approve this refund?")
        .agent("resolve", agent="order-resolve")
        .edge("triage", "lookup_order")
        .edge("lookup_order", "needs_refund")
        .edge("approve_refund", "resolve")
        .edge("resolve", "__end__")
    )


WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="order-support",
    name="Order Support",
    builder=build,
    prompt_refs=["order-support-system", "refund-policy"],
    triggers=["order_status", "refund", "tracking", "return"],
    priority=10,
    description="Handles order status lookups, refunds and tracking.",
    tags=["support", "orders"],
)
