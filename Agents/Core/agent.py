"""AgentSpec — the resolved, runtime form of AgentConfig.

Produced by `AgentBuilder` (builder pattern). Holds live objects
(memory instances, tool executors, retriever) instead of registry keys.
Not JSON-serializable by design; serialize the AgentConfig instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from Agents.LLM.provider import LLMProvider
    from Services.Memory.memory import BaseMemory
    from Services.RAG.Pipeline.pipeline import RAGPipeline
    from Agents.Tools.executor import ToolExecutor
    from Agents.Patterns.base import AgenticPattern


@dataclass
class AgentSpec:
    name: str
    pattern: "AgenticPattern"
    llm: "LLMProvider"
    memory: dict[str, "BaseMemory"] = field(default_factory=dict)
    rag: "RAGPipeline | None" = None
    tools: "ToolExecutor | None" = None
    system_prompt: str = ""
    prompt_template: Any | None = None       # resolved PromptTemplate
    prompt_vars: dict[str, Any] = field(default_factory=dict)
    max_iterations: int = 10
    timeout_s: float = 120.0
    metadata: dict[str, Any] = field(default_factory=dict)
