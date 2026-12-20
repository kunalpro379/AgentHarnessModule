---
name: agent-browser
description: Fast browser automation CLI and MCP for AI agents (vercel-labs/agent-browser). Chrome/Chromium via CDP with accessibility-tree snapshots and @eN element refs.
---

# agent-browser

Use `agent-browser` (either via the `agent-browser` MCP server or `Agents/Tools/BrowserTools.py`) for web browsing and interactive browser automation.

## Core Loop
1. `browser_open(url)` — navigate to the target URL.
2. `browser_snapshot(interactive_only=True)` — inspect interactive elements and get `@e1`, `@e2`, ... refs.
3. `browser_click("@e1")` / `browser_fill("@e2", "text")` — act on refs from the latest snapshot.
4. Re-snapshot after navigation or DOM changes before reusing refs.
5. `browser_close()` — close the browser session when finished.

## CLI Reference
Run `agent-browser skills get core` to load the full reference from the installed CLI.
