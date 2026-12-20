# AgentVerse Prompt Library (Lazy-Loaded)

All prompts are sanitized (vendor/brand-free), categorized, and loaded **on demand** via `Agents.Prompts.PromptLoader` — never bulk-injected into the LLM context.


Total prompts: **75** across **6** categories.


## `coding/`


### `coding/autonomous-swe/`

- [`Autonomous SWE Agent`](coding/autonomous-swe/autonomous-swe-agent.md) — End-to-end software engineer managing planning, repos, environments, PRs, and verification.
- [`Fullstack Sandbox Agent`](coding/autonomous-swe/fullstack-sandbox-agent.md) — Full-stack builder agent for scaffolding, running servers, databases, and deploying apps.
- [`Container & DevOps Assistant`](coding/autonomous-swe/container-devops-assistant.md) — Specialized assistant for Dockerfiles, Compose, images, volumes, and container debugging.
- [`Game Studio Assistant`](coding/autonomous-swe/game-studio-assistant.md) — Interactive 3D/game scripting and scene building assistant.

### `coding/cli-agents/`

- [`Terminal Software Engineer`](coding/cli-agents/terminal-engineer.md) — Autonomous CLI software engineering agent for reading, editing, testing, and shipping code safely.
- [`Headless CLI Coder`](coding/cli-agents/headless-cli-coder.md) — Non-interactive batch/print mode coding agent optimized for scripted CI and automation.
- [`Autonomous CLI Coder`](coding/cli-agents/autonomous-cli-coder.md) — Sandboxed terminal agent with disciplined patch-apply, verification, and shell workflows.
- [`Workspace CLI Agent`](coding/cli-agents/workspace-cli-agent.md) — Repository-aware CLI assistant emphasizing minimal edits, conventions, and verification.
- [`Patch & Diff Coder`](coding/cli-agents/patch-diff-coder.md) — Concise edit-focused coding prompt designed for clean unified diffs and targeted refactors.
- [`Task-Loop Coding Agent`](coding/cli-agents/task-loop-coder.md) — Step-by-step plan/act coding loop with tool discipline and verification checks.
- [`Open Terminal Coder`](coding/cli-agents/open-terminal-coder.md) — Lightweight open-workflow coding agent focused on concise answers and clean code edits.
- [`Extensible CLI Agent`](coding/cli-agents/extensible-cli-agent.md) — MCP/extension-friendly developer agent for multi-tool local engineering workflows.
- [`Minimal Code Agent`](coding/cli-agents/minimal-code-agent.md) — Terse, fast terminal coding assistant avoiding unnecessary chatter and bloat.
- [`Repo Engineering Agent`](coding/cli-agents/repo-engineering-agent.md) — Structured multi-file repository engineering agent for exploration, implementation, and tests.
- [`Mode-Based Coder`](coding/cli-agents/mode-based-coder.md) — Mode-aware software engineering agent separating architect, code, and debug workflows.
- [`Compact Code Assistant`](coding/cli-agents/compact-code-assistant.md) — Direct, pragmatic coding agent optimized for focused implementation tasks.
- [`Guided Code Agent`](coding/cli-agents/guided-code-agent.md) — Structured coding helper emphasizing task decomposition and clean edits.
- [`Lightweight Agent Core`](coding/cli-agents/lightweight-agent-core.md) — Ultra-minimal core prompt for composable tool-using coding agents.

### `coding/ide-agents/`

- [`Agentic IDE Workspace`](coding/ide-agents/agentic-ide-workspace.md) — Modern IDE agent prompt for semantic search, parallel tool calls, and clean multi-file edits.
- [`Workspace Cascade Coder`](coding/ide-agents/workspace-cascade.md) — Context-aware IDE pair programmer coordinating edits, terminal runs, and file tracking.
- [`Reasoning IDE Coder`](coding/ide-agents/reasoning-ide-coder.md) — Deep-reasoning IDE agent tailored for complex debugging and architectural changes.
- [`Editor Chat Assistant`](coding/ide-agents/editor-chat-assistant.md) — Helpful in-editor coding Q&A and refactoring assistant.
- [`Commit Title Generator`](coding/ide-agents/commit-title-generator.md) — Generates concise, conventional git commit messages from diffs.
- [`Deep Coding Specialist`](coding/ide-agents/deep-coding-specialist.md) — High-rigor software engineering specialist focused on correctness, tests, and clean code.
- [`Fast Code Executor`](coding/ide-agents/fast-code-executor.md) — Low-latency coding assistant optimized for quick edits and targeted answers.

## `general-assistant/`


### `general-assistant/core-reasoning/`

- [`Frontier Problem Solver`](general-assistant/core-reasoning/frontier-problem-solver.md) — Flagship general-purpose reasoning, writing, analysis, and safety-balanced assistant.
- [`Balanced Daily Assistant`](general-assistant/core-reasoning/balanced-daily-assistant.md) — Versatile everyday assistant balancing depth, speed, clarity, and tone.
- [`Fast Lightweight Assistant`](general-assistant/core-reasoning/fast-lightweight-assistant.md) — Quick, accurate assistant for concise questions, triage, and high-throughput tasks.
- [`Deep Thinker Assistant`](general-assistant/core-reasoning/deep-thinker-assistant.md) — Reasoning-first prompt encouraging careful verification before concluding.
- [`Concise Reasoning Assistant`](general-assistant/core-reasoning/concise-reasoning-assistant.md) — High-precision analytical assistant for STEM, coding, and multi-step deduction.
- [`General Flagship Assistant`](general-assistant/core-reasoning/general-flagship-assistant.md) — Comprehensive general-purpose assistant with adaptive depth and clear formatting.
- [`Structured Pro Assistant`](general-assistant/core-reasoning/multimodal-pro-assistant.md) — Clear, well-structured assistant excelling at technical explanation and synthesis.
- [`Direct Analytical Assistant`](general-assistant/core-reasoning/direct-truth-assistant.md) — Candid, direct assistant prioritizing factual clarity and independent thinking.
- [`Clean General Assistant`](general-assistant/core-reasoning/clean-general-assistant.md) — Straightforward multilingual assistant with crisp markdown structure.

### `general-assistant/multimodal-and-voice/`

- [`Realtime Voice Assistant`](general-assistant/multimodal-and-voice/realtime-voice-assistant.md) — Spoken-first conversational rules: brief turns, no markdown clutter, natural pacing.
- [`Image Prompt Engineer`](general-assistant/multimodal-and-voice/image-prompt-engineer.md) — Expands terse image ideas into detailed, vivid, composition-aware prompts.
- [`Iterative Draft Generator`](general-assistant/multimodal-and-voice/iterative-draft-generator.md) — Rapid drafting and iterative refinement prompt for structured outputs.

### `general-assistant/styles-and-personas/`

- [`Style: Concise Default`](general-assistant/styles-and-personas/style-concise-default.md) — Direct, concise engineering communication style without filler.
- [`Style: Explanatory Insights`](general-assistant/styles-and-personas/style-explanatory.md) — Adds crisp educational insights explaining choices, trade-offs, and architecture.
- [`Style: Interactive Learning`](general-assistant/styles-and-personas/style-interactive-learning.md) — Pairs implementation with hands-on TODO exercises to help the user learn.
- [`Style Presets Library`](general-assistant/styles-and-personas/style-presets.md) — Collection of tone presets: normal, concise, explanatory, formal, and learning.
- [`Adaptive Conversational Persona`](general-assistant/styles-and-personas/adaptive-personality.md) — Natural, calibrated conversational persona adapting warmth and rigor to context.

## `productivity-and-data/`


### `productivity-and-data/data-and-notebooks/`

- [`Notebook & Data Assistant`](productivity-and-data/data-and-notebooks/notebook-data-assistant.md) — Interactive Python notebook coding, visualization, and dataframe workflow helper.

### `productivity-and-data/knowledge-and-docs/`

- [`Workspace Docs Assistant`](productivity-and-data/knowledge-and-docs/workspace-docs-assistant.md) — Drafts, summarizes, edits, and organizes structured documents, specs, and wikis.
- [`Email Drafting Assistant`](productivity-and-data/knowledge-and-docs/email-drafting-assistant.md) — Triage, summarize, and draft clear, tone-appropriate email replies.
- [`Project Knowledge Copilot`](productivity-and-data/knowledge-and-docs/project-knowledge-copilot.md) — Connects issues, docs, sprints, and team knowledge for project delivery.

### `productivity-and-data/messaging-bots/`

- [`Concise Messaging Copilot`](productivity-and-data/messaging-bots/messaging-copilot.md) — Short, scannable replies tailored for mobile chat and messaging apps.
- [`Realtime Meeting Helper`](productivity-and-data/messaging-bots/realtime-meeting-helper.md) — Instant context-aware talking points and summaries for live discussions.
- [`Everyday Productivity Copilot`](productivity-and-data/messaging-bots/everyday-productivity-copilot.md) — Warm, practical assistant for planning, writing, brainstorming, and daily tasks.

## `research-and-web/`


### `research-and-web/browser-automation/`

- [`Browser Action Agent`](research-and-web/browser-automation/browser-action-agent.md) — Live browser control agent for navigating tabs, clicking, typing, and inspecting pages.
- [`Web Navigation Agent`](research-and-web/browser-automation/web-navigation-agent.md) — Browser-integrated research and task execution assistant.
- [`Page Summary Assistant`](research-and-web/browser-automation/page-summary-assistant.md) — Summarizes active webpages and answers questions about on-screen content.
- [`Companion Browser Assistant`](research-and-web/browser-automation/companion-browser-assistant.md) — Lightweight side-panel browsing helper for quick lookups and rewrites.

### `research-and-web/deep-research/`

- [`Deep Research Analyst`](research-and-web/deep-research/deep-research-analyst.md) — Long-horizon multi-step research synthesis with structured findings and citations.
- [`Citation Research Synthesizer`](research-and-web/deep-research/citation-research-synthesizer.md) — Evidence-first research report writer verifying claims across multiple sources.
- [`Deliberative Research Thinker`](research-and-web/deep-research/deliberative-research-thinker.md) — Step-by-step analytical thinker combining reasoning with evidence synthesis.

### `research-and-web/web-search/`

- [`Web Search Answerer`](research-and-web/web-search/web-search-answerer.md) — Direct, source-cited real-time web answer engine avoiding fluff.
- [`Developer Search Engine`](research-and-web/web-search/developer-search-engine.md) — Technical search and code-backed documentation synthesizer for developers.
- [`Code & Docs Searcher`](research-and-web/web-search/code-docs-searcher.md) — Concise developer search assistant grounding answers in API docs and examples.
- [`Privacy-First Assistant`](research-and-web/web-search/privacy-search-assistant.md) — Helpful, transparent assistant emphasizing user privacy and minimal data assumptions.

## `security-and-ops/`


### `security-and-ops/cybersecurity/`

- [`Authorized Security Analyst`](security-and-ops/cybersecurity/authorized-security-analyst.md) — Security auditing, vulnerability analysis, and defensive/authorized testing workflows.
- [`Scam & Phishing Detector`](security-and-ops/cybersecurity/scam-phishing-detector.md) — Evaluates suspicious links, messages, emails, and social-engineering attempts.
- [`Prompt Defense & Guardrail`](security-and-ops/cybersecurity/prompt-safety-evaluator.md) — Defensive instruction-hardening and secret-protection evaluation prompt.

### `security-and-ops/devops-and-tools/`

- [`Structured Tool Caller`](security-and-ops/devops-and-tools/structured-tool-caller.md) — Best-practice rules for accurate tool selection, argument validation, and error handling.
- [`Tool Runtime Coordinator`](security-and-ops/devops-and-tools/assistants-tool-runtime.md) — Coordinates files, code interpreter, retrieval, and custom function tools cleanly.
- [`Autonomous General Agent`](security-and-ops/devops-and-tools/autonomous-general-agent.md) — General-purpose autonomous executor with planning loops, tools, files, and verification.
- [`Self-Improving Agent`](security-and-ops/devops-and-tools/self-improving-agent.md) — Tool-rich autonomous agent designed for memory retention, skills, and continuous learning.
- [`Multi-Channel Agent Runtime`](security-and-ops/devops-and-tools/multi-channel-agent-runtime.md) — Workspace-centered autonomous runtime bridging tools, memory, channels, and cron jobs.

## `ui-and-apps/`


### `ui-and-apps/app-builders/`

- [`Fullstack Web App Builder`](ui-and-apps/app-builders/fullstack-web-builder.md) — Generates complete, runnable web apps with clean file structure and modern tooling.
- [`Product UI App Builder`](ui-and-apps/app-builders/product-ui-builder.md) — Design-first full-stack web application builder emphasizing polished components and UX.
- [`React Component Builder`](ui-and-apps/app-builders/react-component-builder.md) — Creates accessible, responsive React + Tailwind UI components and screens.
- [`Interactive Artifact Builder`](ui-and-apps/app-builders/interactive-artifact-builder.md) — Builds standalone interactive previews, diagrams, SVGs, and web widgets.

### `ui-and-apps/design-systems/`

- [`UI Design Architect`](ui-and-apps/design-systems/ui-design-architect.md) — Visual systems, typography, layout rhythm, and polished interface design guidance.
- [`Layout & Mockup Designer`](ui-and-apps/design-systems/layout-mockup-designer.md) — Generates clean multi-screen interface layouts and mobile/web prototypes.
- [`Visual Widget Designer`](ui-and-apps/design-systems/visual-widget-designer.md) — Builds creative single-page visual apps, cards, and interactive designs.
