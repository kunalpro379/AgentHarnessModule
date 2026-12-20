"""PromptBuilder — assembles the final message list for one LLM call.

Chain-of-responsibility assembly:
    template.render(vars)
      + system sections from attached skills
      + RAG stuffed context (retrieve_and_stuff)
      + memory recall block
      + conversation history (already context-managed)
      + current user input
    → context_window_manager.prepare() → messages[]
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from Agents.Core.config import ContextConfig
    from Agents.ContextMgmt.context import ContextWindowManager
    from Services.Memory.memory import BaseMemory
    from Services.RAG.Pipeline.pipeline import RAGPipeline
    from Agents.Prompts.template import PromptTemplate


class PromptBuilder:
    def __init__(
        self,
        template: "PromptTemplate | None" = None,
        rag: "RAGPipeline | None" = None,
        memory: "dict[str, BaseMemory] | None" = None,
        context_mgr: "ContextWindowManager | None" = None,
    ) -> None:
        ...

    def with_template(self, template: "PromptTemplate") -> "PromptBuilder": ...
    def with_vars(self, **vars: Any) -> "PromptBuilder": ...
    def with_skill_sections(self, sections: list[str]) -> "PromptBuilder": ...
    def with_rag_context(self, query: str) -> "PromptBuilder": ...
    def with_memory_context(self, query: str, k: int = 5) -> "PromptBuilder": ...

    async def build(self, user_input: str) -> list[dict[str, str]]:
        """Final fitted messages list ready for LLMProvider.generate()."""
        ...
