"""Agent-driven HITL prompt tool: lets the harness decide true_false, options, or input mode."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolError, ToolOutput

HITL_SYSTEM_GUIDANCE = (
    "[HITL Guidance] Use the `ask_human` tool whenever: (1) an instruction is ambiguous and you want to help "
    "the user understand tradeoffs or choose options clearly, (2) you need confirmation before an important step, or "
    "(3) you want to learn a user preference (pass `preference_key`, e.g. 'response_style', 'deliverable_format', "
    "'risk_appetite', 'focus_domain', 'language'). Choose the best `mode` dynamically: `true_false` for yes/no, "
    "`options` for single choice, `multi_select` for selecting multiple items, `form` with `fields` for structured "
    "multi-field input (e.g. email recipients, loan parameters), or `input` for open answers."
)


class HitlPromptManager:
    """Coordinates agent-initiated HITL questions (true_false, options, multi_select, form, input)."""

    def __init__(self, emitter: Optional[Callable[[str, Dict[str, Any]], None]] = None):
        self.emitter = emitter

    def build_request(
        self,
        question: str,
        mode: str = "input",
        options: Optional[List[str]] = None,
        risk: str = "HITL_QUESTION",
        title: str = "Agent Question",
        preference_key: str = "",
        fields: Optional[List[Dict[str, Any]]] = None,
        allow_custom: bool = True,
    ) -> Dict[str, Any]:
        allowed_modes = ("true_false", "options", "multi_select", "form", "input", "permission")
        normalized_mode = mode if mode in allowed_modes else "input"
        if normalized_mode in ("options", "multi_select") and not options:
            normalized_mode = "input"
        if normalized_mode == "form" and not fields:
            normalized_mode = "input"
        return {
            "id": f"hitl_q_{int(time.time() * 1000)}",
            "type": "hitl_question",
            "mode": normalized_mode,
            "title": title,
            "question": question,
            "description": question,
            "options": list(options or []),
            "fields": list(fields or []),
            "allow_custom": bool(allow_custom),
            "risk": risk,
            "preference_key": preference_key,
        }


def register_ask_human_tool(registry: Any, ask_callback: Callable[[Dict[str, Any]], str]) -> None:
    """Register the ask_human tool on a ToolRegistry so the Harness can ask structured HITL questions."""
    def ask_human(
        question: str,
        mode: str = "input",
        options: list[str] | None = None,
        title: str = "Agent Question",
        preference_key: str = "",
        fields: list[dict[str, Any]] | None = None,
        allow_custom: bool = True,
    ) -> ToolOutput:
        """Ask the human user a dynamic clarifying question, choice, multi-select, or structured form.

        Set mode='true_false' for yes/no confirmations, mode='options' with a list of options
        for single-choice, mode='multi_select' for selecting multiple options, mode='form' with
        `fields` ([{name, label, type, required, placeholder, options}]) for structured input,
        or mode='input' for free-text input. Optionally set `preference_key` to persist the
        user's answer into their preference memory & Memory Graph.
        """
        req = HitlPromptManager().build_request(
            question=str(question or ""),
            mode=str(mode or "input"),
            options=list(options or []),
            title=str(title or "Agent Question"),
            preference_key=str(preference_key or ""),
            fields=list(fields or []),
            allow_custom=bool(allow_custom),
        )
        answer = ask_callback(req)
        return ToolOutput(content=f"User answered: {answer}")

    registry.register(ask_human, name="ask_human", risk=Risk.READ)


def register_handoff_tool(registry: Any, handoff_callback: Callable[[Dict[str, Any]], str]) -> None:
    """Register handoff_to_user: pause the loop, surface a message, resume with the reply."""
    from Agents.Types.Interrupt import HANDOFF_INTERRUPT_NAME

    def handoff_to_user(message: str) -> ToolOutput:
        """Pause the agent loop and hand a message to the user for input.

        The loop resumes with the user's reply as this tool's result.

        Args:
            message: The message to surface to the user.
        """
        msg = str(message or "").strip()
        if not msg:
            raise ToolError("message must not be empty")
        req = {
            "id": f"handoff_{int(time.time() * 1000)}",
            "type": "handoff",
            "interrupt": HANDOFF_INTERRUPT_NAME,
            "mode": "input",
            "title": "Agent Handoff",
            "question": msg,
            "description": msg,
            "options": [],
            "risk": "HANDOFF",
        }
        answer = handoff_callback(req)
        return ToolOutput(f"User responded: {answer}")

    registry.register(handoff_to_user, name="handoff_to_user", risk=Risk.READ)
