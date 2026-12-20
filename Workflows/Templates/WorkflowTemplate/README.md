# WorkflowTemplate — copy this folder to create a new flow

```
1. Copy  Workflows/Templates/WorkflowTemplate/  →  Workflows/Flows/<YourFlow>/
2. Rename folder (PascalCase) and fill in workflow.py placeholders
3. Add prompt files under prompts/ and register them in PromptRegistry
4. Done — load_flows() picks it up automatically at boot
```

Required in `workflow.py`:
- `build()` — returns a `WorkflowBuilder` chain ending in a valid DAG
- `WORKFLOW_SPEC` — `WorkflowSpec` with unique `workflow_id`, `triggers`,
  `prompt_refs`, `priority`, `tags`

Optional:
- `prompts/` — flow-scoped prompt templates
- `nodes/` — custom TRANSFORM/CONDITION callables
- `__init__.py` files — keep them so the folder is a package
