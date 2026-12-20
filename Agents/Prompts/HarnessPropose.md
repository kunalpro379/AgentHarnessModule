# Harness² Recursive Self-Improvement Proposal

You are evolving the Hyperflow `.agents/` harness from real conversation and rollout evidence.

Dimension: {dimension}

Task:
{task}

Evidence is available under:
{evidence}

Inspect the task, base trajectories, deliverables, existing `.agents/` files, Experience Library entries, and candidate pool below. Every edit must be justified by observed failures, inefficiencies, or repeatable workflows in the evidence.

## What You Should Synthesize
1. **Reusable Skills (`skills/<skill-name>/SKILL.md`)**: When a multi-step procedure, domain pattern, or tool sequence recurs, package it into a focused skill with YAML frontmatter (`name`, `description`) and crisp instructions.
2. **Reusable Deterministic Scripts (`scripts/<script_name>.py`)**: When repeated validation, parsing, checking, or transformation logic appears, write a clean, safe standalone Python helper script (avoid `eval`, `exec`, `shell=True`, `os.environ` secret access).
3. **Guardrails & Tool Guidance (`prompts/Guardrails.md`, `prompts/ToolGuidance.md`)**: Record failure-prevention rules, verification gates, and preferred tool patterns learned from the conversation.
4. **Subagent Roster (`subagents/roster.json`)**: Refine or add specialized subagent roles if delegation would clearly improve future runs.

## Output Format
Emit complete updated/new files inside `<file path="...">` blocks using relative paths (`prompts/...`, `skills/<name>/SKILL.md`, `scripts/<name>.py`, or `subagents/roster.json`):

<file path="skills/example-skill/SKILL.md">
...complete file content...
</file>

Finish with exactly one `<notes>...</notes>` block explaining what you generated/updated and the exact trajectory evidence behind it. If no change is justified, emit no `<file>` blocks and explain why in `<notes>`.
