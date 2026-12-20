# agentverse/prompts

Prompt templates + the builder that assembles final messages.

| File | Contents |
|---|---|
| `template.py` | `PromptTemplate` (system/user/sections, jinja2 engine), `MessageTemplate`, `PromptRef`. |
| `registry.py` | `PromptRegistry` — name/path → template; `register_dir` scans template dirs. |
| `builder.py` | `PromptBuilder` — fluent assembly: template vars + skill sections + RAG context + memory recall + history → context-managed `messages[]`. |

`AgentConfig.system_prompt` / `prompt_template` / `prompt_vars` select and
parameterize templates; skills can inject extra prompt sections.
