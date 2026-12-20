"""Context injector that combines recent thread turns and local vector DB semantic matches."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


class ContextInjector:
    """Builds context-aware prompts from ThreadStore history and LocalVectorStore."""

    def __init__(self, thread_store: Any = None, vector_store: Any = None):
        self.thread_store = thread_store
        self.vector_store = vector_store

    def build_prompt(
        self,
        user_message: str,
        *,
        session_id: str,
        max_recent_turns: int = 10,
        max_vector_hits: int = 3,
    ) -> str:
        sections: List[str] = []

        # 1. Semantic memory retrieval from local vector DB
        if self.vector_store is not None:
            hits = self.vector_store.search(
                user_message,
                session_id=session_id,
                top_k=max_vector_hits,
                min_score=0.12,
            )
            if hits:
                mem_lines = ["[Relevant Prior Context (Vector Memory)]"]
                for h in hits:
                    snippet = str(h.get("content", "")).strip()[:600]
                    if snippet:
                        mem_lines.append(f"- ({h.get('role', 'user')}, score={h.get('score')}): {snippet}")
                if len(mem_lines) > 1:
                    sections.append("\n".join(mem_lines))

        # 2. Recent chronological turns from ThreadStore
        if self.thread_store is not None:
            history: List[Dict[str, Any]] = self.thread_store.get_history(session_id)
            # Exclude the current user message if it was just appended
            if history and history[-1].get("role") == "user" and history[-1].get("content") == user_message:
                history = history[:-1]
            recent = history[-max_recent_turns:]
            if recent:
                turn_lines = ["[Previous Conversation Thread]"]
                for turn in recent:
                    role = str(turn.get("role", "user")).upper()
                    content = str(turn.get("content", "")).strip()
                    if content:
                        turn_lines.append(f"{role}: {content[:1500]}")
                if len(turn_lines) > 1:
                    sections.append("\n".join(turn_lines))

        if not sections:
            return user_message

        from Agents.HITL.AskHuman import HITL_SYSTEM_GUIDANCE
        sections.append(HITL_SYSTEM_GUIDANCE)
        sections.append(f"[Current User Request]\n{user_message}")
        return "\n\n".join(sections)
