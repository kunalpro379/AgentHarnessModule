# Flows — one folder per workflow

Each workflow gets its own folder: `Workflows/Flows/<Name>/`

```
Flows/
└── OrderSupport/
    ├── workflow.py      # builds the graph + exports WORKFLOW_SPEC
    ├── prompts/         # prompt templates specific to this flow
    └── nodes/           # custom node callables (optional)
```

`workflow.py` convention:

```python
from Workflows.Core import WorkflowBuilder
from Workflows.Registry import WorkflowSpec

def build() -> WorkflowBuilder:
    return (WorkflowBuilder("order-support")
        .agent("triage", agent=...)
        ...)

WORKFLOW_SPEC = WorkflowSpec(
    workflow_id="order-support",
    name="Order Support",
    builder=build,
    prompt_refs=["order-support-system"],
    triggers=["order_status", "refund"],
    priority=10,
    description="Handles order status, refunds, tracking.",
    tags=["support"],
)
```

At boot, each flow's `WORKFLOW_SPEC` is registered into
`Workflows.Registry.WorkflowRegistry` (wired via `Container`).
`Workflows.Context.WorkflowContextBuilder` then combines registry +
prompt refs into the context an agent sees — what exists, which
intent triggers which flow, and which prompts to use.
