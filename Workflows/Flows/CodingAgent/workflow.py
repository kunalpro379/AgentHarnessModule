from __future__ import annotations

from Workflows.Registry import WorkflowSpec


WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="coding-agent",
    name="Coding Agent",
    execution_mode="agent",
    triggers=["code", "coding", "bug", "implement", "refactor", "test", "build"],
    priority=9,
    description=(
        "Inspect the workspace, plan the change, edit only relevant files, run focused "
        "tests/build checks, and report the resulting diff using the harness coding tools."
    ),
    tags=["coding", "development"],
)
