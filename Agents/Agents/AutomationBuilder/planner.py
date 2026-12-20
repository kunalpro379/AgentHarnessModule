"""NL workflow description -> WorkflowSpec dict via the base model."""
from __future__ import annotations

from typing import Any

from Agents.Agents.AgentBuilder.spec import known_tool_names
from Agents.Agents.AgentBuilder.pattern_runner import supported_pattern_keys
from Agents.Agents.AutomationBuilder.workflow_spec import (
    NodeSpec, WorkflowSpec, slugify)
from Agents.Agents.DesignPatterns._base import call_json


PLANNER_SYSTEM = """You are the Hyperflow AutomationBuilder planner.
Convert the user's natural-language automation request into ONE strict JSON
object (a WorkflowSpec). No prose, no markdown fences.

Schema:
{
  "name": "short-kebab-name",
  "description": "one-line summary",
  "input": "default task text passed to the first node (may be empty)",
  "nodes": [
    {
      "id": "node-id",
      "type": "agent" | "llm" | "function",
      "task": "optional instruction overriding the incoming text",
      "agent": "agent-name" | {inline AgentBlueprint} | "",
      "prompt": "system prompt for llm nodes",
      "function": "registry-or-dotted-name for function nodes",
      "params": {},
      "preset": "minimal"|"full"|null,
      "max_steps": int|null,
      "workspace": null,
      "sandbox": null,
      "pattern": "optional DesignPatterns key for agent nodes",
      "pattern_params": {},
      "join": false
    }
  ],
  "edges": [{"from": "a", "to": "b", "condition": "always"}],
  "output": "node-id or empty",
  "schedule": {"enabled": false, "interval_seconds": 0}
}

Node types:
- agent: full Harness sub-agent. Set "agent" to a known agent name when one
  fits; otherwise an inline blueprint {"name","mode","system_prompt","tools",
  "preset","max_steps"}. Inline blueprint tools must come from: __TOOLS__.
  Optional blueprint "pattern" may be one of: __WRAPPERS__.
- llm: single model call; "prompt" is the system prompt, node input is the user
  message. Use for cheap transform/summarize steps.
- function: deterministic; "function" is a registry name (echo, uppercase,
  lowercase, strip, write_file, append_file, json_extract, template,
  notify_log, truncate, stock_report) or dotted path.

Graph semantics:
- Nodes with no incoming edges are entry points and may run in PARALLEL.
- Fan-out: edges a->b and a->c run b and c concurrently (up to 4 workers).
- Fan-in: a node with "join": true waits for ALL upstream nodes to finish
  before running, then receives every passing upstream output. Use join on
  merge/synthesize steps.
- condition only when branching: "always" | "contains:<text>" |
  "not_contains:<text>" (matched against the source node's output).
- schedule.enabled=true + interval_seconds ONLY when the user asked for
  recurring/periodic runs.
- output: id of the node whose text is the automation result (default: sink).

Patterns (agent nodes only): set node "pattern" + "pattern_params" to reuse a
DesignPatterns catalog pattern instead of a plain agent loop. Useful keys:
A2_react (tool-using loop), A3_planner_executor (plan then execute),
A4_query_decomposition (split+answer parts), A5_reflection (critique+revise),
C1_chaining (ordered stages), C3_parallelization (fan-out workers),
C4_orchestrator_workers (decompose into subtasks), C6_debate (multi-critic),
D1_verification_loop (generate+verify until rubric passes),
D3_human_checkpoint (gate output for approval). Omit "pattern" for a plain run.
"""


def plan_workflow(description: str, model, known_agents=None) -> dict[str, Any]:
    agents_hint = ", ".join(sorted(known_agents or [])) or "(none stored yet)"
    system = (PLANNER_SYSTEM
              .replace("__AGENTS__", agents_hint)
              .replace("__TOOLS__",
                       ", ".join(sorted(known_tool_names())))
              .replace("__WRAPPERS__", ", ".join(supported_pattern_keys())))
    user = (f"Automation request: {description}\n\n"
            "Known stored agents you may reference: " + agents_hint + "\n\n"
            "Return the WorkflowSpec JSON now.")
    raw = call_json(model, system, user)
    if not isinstance(raw, dict):
        raise ValueError("planner did not return a JSON object")
    data = dict(raw)
    if data.get("name"):
        data["name"] = slugify(str(data["name"]))
    spec = WorkflowSpec.from_dict(data)
    return spec.to_dict()


def fallback_workflow(description: str) -> dict[str, Any]:
    spec = WorkflowSpec(
        name=slugify(description[:48] or "automation"),
        description=description[:200],
        nodes=[NodeSpec.from_dict({
            "id": "step-1", "type": "llm",
            "prompt": "You are a precise automation step. Complete the task.",
        })],
        edges=[], output="",
    ).validate()
    return spec.to_dict()


def plan_workflow_safe(description: str, model,
                       known_agents=None) -> dict[str, Any]:
    try:
        return plan_workflow(description, model, known_agents=known_agents)
    except Exception:
        return fallback_workflow(description)
