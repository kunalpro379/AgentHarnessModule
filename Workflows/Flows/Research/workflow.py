from __future__ import annotations

from Workflows.Registry import WorkflowSpec


WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="research",
    name="Research",
    execution_mode="agent",
    triggers=["research", "investigate", "compare", "sources", "evidence", "report"],
    priority=7,
    description=(
        "Gather information from multiple public sources with web_search and fetch_url, "
        "compare evidence, distinguish facts from uncertainty, and cite source URLs."
    ),
    tags=["research", "web"],
)
