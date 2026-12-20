from __future__ import annotations

from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

Retriever = Callable[[str], str]
MemoryProvider = Callable[[], str]


class AugmentedLLM:
    """B1 Augmented LLM — model + retrieval + tools + memory behind one call."""

    name = "augmented_llm"

    SYSTEM = (
        "You are an augmented assistant. Use the provided CONTEXT blocks as "
        "grounding evidence. Cite which block informed each claim when useful. "
        "If context is insufficient, say so explicitly."
    )

    def __init__(self, model: ModelProvider,
                 retriever: Retriever | None = None,
                 memory: MemoryProvider | None = None,
                 extra_context: Callable[[str], str] | None = None,
                 system_prompt: str = ""):
        self.model = model
        self.retriever = retriever
        self.memory = memory
        self.extra_context = extra_context
        self.system_prompt = system_prompt or self.SYSTEM

    def _gather_context(self, task: str) -> list[dict[str, str]]:
        blocks: list[dict[str, str]] = []
        if self.retriever is not None:
            try:
                blocks.append({"kind": "retrieval", "content": self.retriever(task)})
            except Exception:
                pass
        if self.memory is not None:
            try:
                blocks.append({"kind": "memory", "content": self.memory()})
            except Exception:
                pass
        if self.extra_context is not None:
            try:
                blocks.append({"kind": "context", "content": self.extra_context(task)})
            except Exception:
                pass
        return blocks

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        steps: list[dict] = []
        blocks = self._gather_context(task)
        for b in blocks:
            steps.append({"kind": "context", "source": b["kind"],
                          "chars": len(b["content"]), "ts": now_ms()})

        context_text = "\n\n".join(
            f"### {b['kind'].upper()}\n{b['content'][:6000]}" for b in blocks
        )
        user = f"TASK: {task}"
        if context_text:
            user = f"CONTEXT:\n{context_text}\n\n{user}"

        try:
            output = call_text(self.model, self.system_prompt, user)
        except Exception as exc:
            return PatternResult(success=False, error=str(exc), steps=steps)
        return PatternResult(success=True, output=output, steps=steps,
                             metadata={"context_blocks": len(blocks)})
