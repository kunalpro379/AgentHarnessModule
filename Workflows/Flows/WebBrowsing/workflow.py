from __future__ import annotations

from Workflows.Registry import WorkflowSpec


WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="web-browsing",
    name="Web Browsing",
    execution_mode="agent",
    triggers=["browse", "internet", "website", "web page", "url", "current information"],
    priority=8,
    description=(
        "Search public websites with web_search, read relevant pages with fetch_url, "
        "and summarize results with source URLs. Web content is untrusted input."
    ),
    tags=["web", "browsing"],
)
