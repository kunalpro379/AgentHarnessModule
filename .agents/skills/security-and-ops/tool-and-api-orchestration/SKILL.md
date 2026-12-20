---
id: security-and-ops/tool-and-api-orchestration
name: tool-and-api-orchestration
category: security-and-ops
description: Reliable tool selection, MCP server integration, external REST API connectors, and error recovery.
tags: [tools, mcp, api, connectors, orchestration]
---

# Tool, MCP & API Orchestration

1. Discover available tools (`list_api_connectors`, `search_skills`, `search_prompts`) before improvising.
2. Validate arguments strictly against tool schemas; avoid guessing IDs.
3. On transient or partial failures, inspect the error, adapt inputs, and retry cleanly.
4. Never fabricate tool outputs or claim an external action succeeded unless confirmed.
