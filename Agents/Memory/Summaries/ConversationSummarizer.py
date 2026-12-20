"""Conversation summaries for long threads.

``ConversationSummarizer.summarize(turns, previous_summary=...)`` returns::

    {"summary": str, "topics": [str], "decisions": [str], "source": "llm" | "fallback"}

With a ``complete(messages) -> str`` callable (OpenAI-style message dicts; a dict with
``"text"`` or an object with ``.text`` is accepted too) the summary is written by the LLM.
Without one, or when the call fails, a deterministic summary is built from detected topics,
decisions and the latest user requests. ``as_text_summarizer()`` adapts it to the
``Callable[[str], str]`` used by ContextMgmt conversation managers.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional, Sequence

from Agents.Memory.Episodic.ConversationMemory import _DECISION, _topics

logger = logging.getLogger(__name__)

Complete = Callable[[List[Dict[str, str]]], Any]

_SYSTEM = (
    "You maintain the running summary of a conversation between a user and an AI assistant. "
    "Merge the previous summary with the new turns. Keep the user's goals, facts they stated, "
    "decisions, open questions and pending follow-ups. Drop greetings and filler. Never invent "
    "details. Reply with plain text only (no headings), at most {max_words} words."
)


def _text_of(out: Any) -> str:
    if out is None:
        return ""
    if isinstance(out, str):
        return out
    if isinstance(out, dict):
        return str(out.get("text") or out.get("content") or "")
    return str(getattr(out, "text", "") or "")


class ConversationSummarizer:
    def __init__(self, complete: Optional[Complete] = None, *, max_words: int = 180,
                 max_turn_chars: int = 1200, max_input_chars: int = 16000) -> None:
        self.complete = complete
        self.max_words = max_words
        self.max_turn_chars = max_turn_chars
        self.max_input_chars = max_input_chars

    @staticmethod
    def _turn_text(t: Dict[str, Any]) -> str:
        return " ".join(str(t.get("content") or t.get("text") or "").split())

    def extract(self, turns: Sequence[Dict[str, Any]]) -> Dict[str, List[str]]:
        user_text = " ".join(self._turn_text(t) for t in turns if str(t.get("role")) == "user")
        decisions: List[str] = []
        for t in turns:
            for sentence in re.split(r"(?<=[.!?])\s+", self._turn_text(t)):
                s = sentence.strip()
                if 12 <= len(s) <= 240 and _DECISION.search(s) and s not in decisions:
                    decisions.append(s)
        return {"topics": _topics(user_text, []), "decisions": decisions[-8:]}

    def fallback(self, turns: Sequence[Dict[str, Any]], previous_summary: str = "") -> str:
        info = self.extract(turns)
        asks = [self._turn_text(t)[:160] for t in turns if str(t.get("role")) == "user"][-6:]
        lines: List[str] = []
        if previous_summary.strip() and not turns:
            return previous_summary.strip()
        if info["topics"]:
            lines.append("Topics: " + ", ".join(info["topics"]))
        if info["decisions"]:
            lines.append("Decisions/follow-ups: " + "; ".join(d[:160] for d in info["decisions"][-4:]))
        lines += [f"- User asked: {a}" for a in asks if a]
        return "\n".join(lines)

    def summarize(self, turns: Sequence[Dict[str, Any]], *, previous_summary: str = "",
                  title: str = "") -> Dict[str, Any]:
        turns = [t for t in turns if self._turn_text(t)]
        info = self.extract(turns)
        summary, source = "", "fallback"
        if self.complete is not None and turns:
            body = "\n".join(f"{str(t.get('role') or 'user').upper()}: {self._turn_text(t)[: self.max_turn_chars]}"
                             for t in turns)[-self.max_input_chars:]
            user = (f"Conversation title: {title or 'untitled'}\n"
                    f"Previous summary:\n{previous_summary.strip() or '(none)'}\n\nNew turns:\n{body}")
            try:
                raw = _text_of(self.complete([{"role": "system", "content": _SYSTEM.format(max_words=self.max_words)},
                                              {"role": "user", "content": user}]))
                summary = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
                source = "llm" if summary else "fallback"
            except Exception as exc:
                logger.warning("LLM conversation summary failed, using fallback: %s", exc)
                summary = ""
        if not summary:
            summary = self.fallback(turns, previous_summary)
        return {"summary": summary, "topics": info["topics"], "decisions": info["decisions"], "source": source}

    def as_text_summarizer(self) -> Callable[[str], str]:
        return lambda text: self.summarize([{"role": "user", "content": text}])["summary"]
