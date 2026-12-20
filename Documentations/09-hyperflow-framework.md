# 09 — Hyperflow framework modules (ported into `Agents/`)

`DONTREADME/Agent` (Hyperflow HarnessAgents, ~480 modules) is now merged into
the `Agents/` tree. Imports were rewritten `Application.Agent.* → Agents.*`.
This doc maps every top-level package to its responsibility.

## Agent core

| package | what lives there |
|---|---|
| `Agents.Agents` | agent implementations & builders: `AgentBuilder/`, `AutomationBuilder/`, `Bidirectional/` (voice), `Checkpoint/`, `Concurrency/`, `ContextManager/`, `DesignPatterns/` (see §patterns), `EventLoops/`, `Experimental/`, `Harness.py`, `Hooks/`, `LoopMinimal`, `Recovery`, `Steering/`, plus `AgentConfig`, `AgentResult`, `AgentState`, `ConfigFile`, `Metadata` |
| `Agents.Core` | our original runtime: `agent.py`, `container.py`, `runtime.py`, `state/`, `events/`, `facade` support, `agent_builder.py` |
| `Agents.HarnessBuilder` | `build_harness(...)` — the assembly point every builder funnels into |
| `Agents.main` / `Agents.Cli` | CLI entry (`python -m Agents.main`) and console helpers |
| `Agents.Paths`, `Agents.Env`, `Agents.Integrations` | workspace/state paths, env loading, module wiring |

## Cognition services

| package | what lives there |
|---|---|
| `Agents.Memory` | memory engine: `AgentMemory`, `CogneeBridge`, `Episodic/`, `Embedding/` (TransformerEmbedder), `Procedural/`, `Summaries/`, plus `Preferences`, `Prospective`, `Recommendations`, `Retrieval`, `Writing` subdomains |
| `Agents.ContextMgmt` | context engineering: `context.py`, `Offload.py`, `Stash.py`, `Builder`, `HarnessTree` |
| `Agents.RAG` | agent-side RAG: `Pipeline/` (rag_graph), `Retrieval/` (service, bm25, embeddings, fusion, mmr, query_rewriter, reranker, router, vector_store, acl_filter), `Ingestion/` (chunkers, parsers, pipeline), `Evaluation/`, `Domain/protocols`. **Note:** most modules here depend on the external `Usecases.Finance` domain pack — see `10-optional-domain-packs.md`. The clean reusable RAG lives in `Services/RAG`. |
| `Agents.DataEngine` | data platform: `engine.py`, `Extraction/`, `Ingestion/`, `Integration/rag_bridge`, `Analytics/` (engine, cube), `Viz/`, `Contracts/`, `Lake/`, `Semantic/`, `Relationships/`. Same `Usecases` caveat. |
| `Agents.Sessions` | `Session.py` — session lifecycle |
| `Agents.Storage` | `EventLog` and other persistence |

## Orchestration

| package | what lives there |
|---|---|
| `Agents.MultiAgents` | `Swarm.py` (SharedContext, Swarm, SwarmNode — graph/swarm orchestration), `Graph.py`, `AgentNetwork.py` (A2A), `AgentToAgentCom/` + `A2A/` (agent-to-agent protocol client/server), `DeepAgents.py`, `Delegate.py`, `OrchestratorTools.py`, `Snapshot.py`, `Spec.py`, `AgentTool.py`, `Base.py`, `_child.py`, `_types.py`, `DesignPatterns/` |
| `Agents.MultiAgents.SwarmHarness` | neural-swarms harness — see `08-swarm-harness.md` |
| `Agents.BackgroundWorkers` | `_engine.py`, `_manager.py` — async background task engine |
| `Agents.Planning` | planning primitives |
| `Agents.Decision` | decision types |
| `Agents.Hooks` + `Agents.Agents.Hooks` | event hook registry |
| `Agents.EventLoops` (under Agents.Agents) | event loop, retry |

## Tooling & integrations

| package | what lives there |
|---|---|
| `Agents.Tools` | `Registry.py` (ToolRegistry), `BaseTool.py`, `Toolset.py`, `executor.py`, `Options.py`, `Vended.py`, `McpRouter.py`, `HyperflowProgrammer.py`, `RepoMap.py`, `RepoSearch.py`, `SafePythonEvalTool.py`, and domain tool packs: `WebTools`, `ShellTool`, `FilesystemTools`, `GitTools`, `CodeTools`, `EditTools`/`Editing`, `SearchTools`, `DocumentTools`, `NotebookTool`, `SqlTools`, `EmailTools`, `BrowserTool`, `ChartTools`, `DataTools`, `DocumentExtractTool`, `HindsightTools`, `HttpTools`, `UtilityTools`, `VerificationTools`, `BuilderTools`, `WorkflowTools`, `AnalyticsTools`, `SupersetTools`, `VKYCTools` |
| `Agents.MCP` | `client.py` (`McpClient`/`MCPClient` alias — stdio JSON-RPC), `Registry.py`, `Servers.py` (connect/load/register helpers), `Meta.py`, `bridge.py` (`MCPBridge`), `ava/` (MCP server assets), `analytics_viz_mcp_server.py`, `excel_mcp_server.py` |
| `Agents.Skills` | `SkillTools.py` (`skills_section`) and skill loading |
| `Agents.Plugins` | plugin discovery (`Utils.ResourceLoader.discover_plugins`) |
| `Agents.Sandbox` | `Sandbox.py`, `ShellProbe.py` — execution sandboxing |

## Safety & governance

| package | what lives there |
|---|---|
| `Agents.HITL` | `Policy.py` (PermissionPolicy, PermissionStore, Risk), `Permission.py` |
| `Agents.Controls` | `policy.py` — runtime control policies |
| `Agents.SelfHealing` | `browser_healer.py` etc. — self-repair loops |
| `Agents.Adaptation` | self-improvement: `AdaptationEngine`, `RolloutExecutor`, `Config/`, `Evidence/`, `Judging/`, `Ledger/`, `Library/` (ExperienceLibrary), `Prompts/`, `Proposals/`, `Reporting/`, `Security/` (StaticSecurityGate), `Selection/` |
| `Agents.Eval` | `Outcome.py` — evaluation outcomes |
| `Agents.Benchmarks` | `BenchmarkAdapter.py`, `BenchmarkFactory`, `GenericBenchmarkAdapter` |

## Infrastructure

| package | what lives there |
|---|---|
| `Agents.LLM` | model clients: `OpenAiCompatibleModel`, `NemotronModel`, `NvidiaModel`, etc. |
| `Agents.Models` | model abstractions |
| `Agents.Observability` + `Agents.Telemetry` | tracing/metrics |
| `Agents.Middleware` | middleware pipeline |
| `Agents.Handlers` | event/message handlers |
| `Agents.Injections` | prompt/context injections |
| `Agents.Types` | shared types (`Messages`, etc.) |
| `Agents.Utils` | `ModelFactory`, `ResourceLoader`, `RuntimeConfig` (profiles, roster, plugins, MCP registry) |
| `Agents.Actions`, `Agents.Media`, `Agents.Cli`, `Agents.Eval` | action/media/cli/eval support |

## Design patterns (`Agents/Agents/DesignPatterns/`)

Grouped implementations usable standalone or via `AgentVerseBuilder.with_patterns`:

- **cognitive** — planner_executor, query_decomposition, react, reflection, reflex, tree_search
- **collaborative** — chaining, debate, orchestrator_workers, parallelization, routing
- **operational** — durable_execution, event_triggers, guardrails, human_checkpoint, improvement_loop, model_routing, verification_loop
- **structural** — augmented_llm, code_action, context_engineering, tiered_memory, tool_selection
- **extended** — context, memory, modes

## How it all fits

```
AgentVerseBuilder (Agents/Builder)
   └─► Agents.AgentConfig + agent_roster + tools/memory/context/workers
        └─► HarnessBuilder.build_harness
             └─► Agents.Agents.Harness  (the runtime)
                  ├─ Tools.Registry + MCP + Skills + Plugins
                  ├─ Memory / ContextMgmt / RAG / Sessions / Storage
                  ├─ MultiAgents (Swarm/Graph/A2A/Delegate) + BackgroundWorkers
                  ├─ DesignPatterns + HITL + Controls + SelfHealing + Adaptation
                  └─ Observability/Telemetry event stream
   └─► SwarmHarness (optional neural-swarms team run, parallel to the harness)
   └─► Workflows (optional bound flows via context builder)
```
