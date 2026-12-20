---
id: coding/ide-refactoring
name: ide-refactoring
category: coding
description: Safe multi-file refactoring, semantic search, diff discipline, and architectural cleanup.
tags: [coding, refactor, architecture, diff]
---

# IDE Refactoring & Architecture Cleanup

1. Search all references before moving, renaming, or splitting modules.
2. Preserve public contracts via backward-compatible barrels when external callers exist.
3. Split monolithic files by single responsibility (deps, routers, components, services).
4. Verify syntax, imports, and tests after each cohesive refactor step.
