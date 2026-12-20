# <WorkflowName> prompts

Prompt templates scoped to this flow only. Reference them from
`WORKFLOW_SPEC.prompt_refs` using their `PromptRegistry` keys.

```
prompts/
├── system.md       # system prompt for this flow's main agent
├── few_shot.md     # optional examples
└── guards.md       # optional output-guard instructions
```
