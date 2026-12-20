---
name: agentverse-architect
description: Create and self-improve reusable specialist agents, spawn dynamic multi-agent swarms across 12 architectures, and plug in workflows, MCP servers, and external API connectors.
---

# AgentVerse Architect Skill

Use this skill whenever a task benefits from specialized agents, dynamic swarms, pluggable workflows, or self-improvement.

## 1. Choose the Right Multi-Agent Architecture

Call `list_multi_agent_architectures` if unsure. Quick guide:
- **Open-ended coding / exploration**: `swarm` (peer handoffs + shared context)
- **Large multi-part project**: `hierarchical` or `deep_agents`
- **Ordered stages (research -> draft -> review)**: `sequential` or `pipeline`
- **Independent parallel work**: `parallel`
- **High-accuracy output / code review**: `reflection`
- **Trade-offs / architecture choices**: `debate`
- **Single best specialist triage**: `router`
- **Unsure**: `adaptive` (auto-selects based on task)

## 2. Create & Reuse Specialist Agents

1. Call `list_custom_agents` to check if a suitable specialist already exists.
2. If not, call `create_agent(name, role, system_prompt, architecture, workflows, tools)`.
3. Keep roles focused and non-overlapping.

## 3. Spawn a Dynamic Swarm

Call `spawn_dynamic_swarm(task, architecture, agents_json, name)`:
- Provide complete context in `task`.
- Pass explicit `[{"name": "...", "role": "..."}]` entries in `agents_json`, or omit to reuse saved custom agents.

## 4. Self-Improve After Execution

When you discover a better pattern, edge case, or mistake during a run, call:
`improve_agent(agent_id, lesson, architecture)`
This increments the agent's version, logs the lesson learned, and updates its system prompt for future runs.

## 5. Plug in External APIs & Workflows

- Use `list_api_connectors` and `call_api_connector` to call user/admin-plugged REST APIs.
- Respect the active workflow list and execute the matching workflow when applicable.
