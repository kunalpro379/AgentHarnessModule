# 13 — AgentVerse Agent Architecture (Complete Component Map)

End-to-end **agent architecture** covering every subsystem inside `Agents/` and `Workflows/` — excluding frontend UI and HTTP/API server layers.

```mermaid
flowchart TB
    %% ============ INPUT & SPEC ============
    GOAL["User Goal / Trigger Event"]
    SPEC["Agent Specification<br/>Goal · Persona · Model · Policies · Tool Grants"]

    %% ============ BUILDER & CORE RUNTIME ============
    subgraph CORE["Harness Core & Assembly (Builder / Agents / Core)"]
        BLD["AgentVerseBuilder<br/>(Assembles Full Agent Runtime)"]
        CONT["DI Container & Types<br/>(Core · Types · Utils)"]
        SESS["Session & State Manager<br/>(Sessions · Checkpoints · Snapshots)"]
        LOOP["Autonomous Agent Loop<br/>(Think -> Plan -> Act -> Observe -> Verify)"]
        ACT["Action Dispatcher & Handlers<br/>(Actions · Handlers · Middleware)"]
        HOOK["Lifecycle Hooks & Injections<br/>(Hooks · Injections · Event Triggers)"]
        CTRL["Controls & Termination Guards<br/>(Step/Token Budgets · Loop Guard · Stop)"]
    end

    %% ============ COGNITION, PLANNING & REASONING ============
    subgraph COG["Cognition, Planning & Decisioning"]
        PLAN["Planning Engine<br/>(Planning · Decomposition · Re-planning)"]
        DEC["Decision Layer<br/>(Decision · Routing · Model Routing)"]
        PAT["26+ Cognitive Patterns (Patterns/)<br/>ReAct · Plan-Execute · Chain · Routing<br/>Reflexion · Evaluator-Optimizer · Orchestrator<br/>Debate · Tree Search · Human Gate · Verification"]
        LLM["LLM & Model Layer (LLM / Models)<br/>Provider Abstraction · Fallbacks · Reasoning Effort"]
        MEDIA["Multimodal & Media Processing<br/>(Media · Vision · Audio · Documents)"]
    end

    %% ============ MEMORY, CONTEXT & RAG ============
    subgraph MEM["Memory, Context & Retrieval"]
        CTX["Context Engineering (ContextMgmt)<br/>Token Budget · Compaction · Turn Window"]
        STM["Short-Term Working Memory"]
        LTM["Long-Term Tiered Memory (Memory)<br/>Episodic · Semantic · Per-User Store"]
        RAG["RAG Pipeline (RAG)<br/>Ingest · Chunk · Embed · Vector/Local Retrieve"]
        DATA["Data Engine & Storage<br/>(DataEngine · Storage · Artifacts)"]
    end

    %% ============ LAZY LIBRARIES & PLUGINS ============
    subgraph LIB["Lazy Discovery Libraries & Plugins (Zero Bloat)"]
        PL["Prompt System (Prompts/)<br/>PromptLoader (75 Sanitized Prompts · 6 Cat / 16 Sub)<br/>PromptRegistry · PromptBuilder · Optimizer · Contract"]
        SL["Skills System (Skills/)<br/>SkillLoader (17 Categorized SKILL.md)<br/>SkillRegistry · SkillHub · SkillTools"]
        PLG["Plugin Loader (Plugins/)<br/>Dynamic Extensions & Capabilities"]
    end

    %% ============ MULTI-AGENT & SWARMS ============
    subgraph MA["Multi-Agent Orchestration & Swarms (MultiAgents/)"]
        ARCH["12-Architecture Router (Architectures.py)<br/>adaptive · swarm · hierarchical · sequential · parallel<br/>router · debate · reflection · graph · network · deep_agents · pipeline"]
        SW["In-Process Swarm<br/>SharedContext · Dynamic Handoffs · Loop Guard"]
        DEEP["Deep Agents & Delegation<br/>DeepAgentOrchestrator · DelegateAgent · AgentTool"]
        GRF["Agent Graph Engine<br/>Graph · GraphBuilder · Node · Edge · Snapshot"]
        NET["Agent Network & A2A<br/>AgentCards · A2A / AgentToAgentCom Client & Server"]
        SH["External SwarmHarness (neural-swarms)<br/>Supervisor · Mailbox · Post Office · World · Budgets"]
        BG["Background Workers (BackgroundWorkers/)<br/>Async Parallel Tasks · Concurrency · Depth Caps"]
    end

    %% ============ ADAPTATION, SELF-HEALING & EVOLUTION ============
    subgraph EVO["Self-Creation, Adaptation & Healing"]
        SELF["Self-Creating Agent Factory (SelfImproving/)<br/>create_agent · list_custom_agents<br/>Binds Role · Architecture · prompt_id · skills · workflows"]
        IMP["Self-Improvement & Feedback<br/>improve_agent · record_feedback · Versioned Changelog<br/>Lessons Learned · Prompt Optimization"]
        ADAPT["Adaptation Engine (Adaptation/)<br/>Runtime Tuning · Strategy Shift · Memory Feedback"]
        HEAL["Self-Healing Engine (SelfHealing/)<br/>Error Recovery · Retry Policies · Tool Repair · Fallback"]
    end

    %% ============ PLUGGABLE WORKFLOWS & TOOLS ============
    subgraph PLUG["Pluggable Workflows & Action Ecosystem"]
        WFR["Workflow Registry & Auto-Loader (Workflows/Registry)<br/>Auto-Discovered Flows · Triggers · ContextBuilder"]
        WFC["Workflow Engine (Workflows/Core)<br/>WorkflowBuilder · WorkflowGraph · WorkflowEngine · Edges"]
        WFA["Universal Adapters (adapters.py)<br/>WorkflowAdapter · LangGraphAdapter<br/>Whole Graph · Individual Nodes · Standalone Tools<br/>state_enricher · result_sink"]
        BRW["Browser Automation (BrowserTool.py)<br/>agent_browser (open · snapshot -i · fill · click · screenshot)"]
        CONN["External API Connectors (ApiConnectors.py)<br/>HTTP/REST Endpoints Exposed as Tools"]
        MCP["MCP Client & Tool Bridge (MCP/)<br/>stdio · HTTP · SSE Servers"]
        TOOLS["Core Tool Registry (Tools/)<br/>Files · Shell · Python · Git · Search · Docs · Email · Memory"]
    end

    %% ============ SAFETY, EVAL & OBSERVABILITY ============
    subgraph GOV["Safety, Evaluation & Observability"]
        HITL["Human-in-the-Loop Gate (HITL/)<br/>Risk Levels · Auto-Approve · Approval Checkpoints · Deny"]
        SBX["Execution Sandbox (Sandbox/)<br/>local · docker · microsandbox"]
        EVAL["Eval & Benchmarks (Eval / Benchmarks)<br/>Scoring · Quality Checks · Regression Suites"]
        OBS["Observability & Telemetry<br/>(Observability · Telemetry · Traces · Events · Cost/Tokens)"]
    end

    OUT["Grounded Output · Deliverables · Updated Memory & State"]

    %% ============ CONNECTIONS ============
    GOAL --> SESS --> BLD
    SPEC --> BLD
    CONT --> BLD
    BLD --> LOOP & ACT & HOOK & CTRL & PLG

    LOOP <--> CTX
    CTX <--> STM & LTM & RAG
    RAG <--> DATA
    LTM --> DATA

    LOOP <--> PLAN & DEC & PAT & LLM & MEDIA
    LOOP -. "Lazy search & load" .-> PL & SL & PLG

    LOOP --> ACT
    ACT --> HOOK
    ACT --> ARCH & SELF & BG & WFA & WFR & BRW & CONN & MCP & TOOLS

    SELF --> ARCH
    ARCH --> SW & DEEP & GRF & NET & SH
    BG --> DEEP & SW
    SW & DEEP & GRF & NET -. "Lazy prompt_id & skills" .-> PL & SL

    WFR --> WFC
    WFA --> WFC
    WFA <--> MEM
    WFA -. "Lazy prompt_id & skills" .-> PL & SL

    ACT --> HITL --> SBX --> CTRL
    SBX --> HEAL
    HEAL -. "Retry / Repair / Fallback" .-> LOOP
    HEAL -. "Model Fallback" .-> LLM

    LOOP & ARCH & WFA & SBX --> OBS
    OBS --> EVAL
    EVAL --> OUT
    EVAL -. "Scores & Diagnostics" .-> ADAPT & IMP
    ADAPT --> DEC & CTX
    IMP --> SELF & PL
    OUT --> LTM & SESS
```
