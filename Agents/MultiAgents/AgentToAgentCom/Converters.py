from __future__ import annotations

import json
from typing import Any

from Agents.Agents.AgentResult import AgentResult

from .Models import AgentToAgentComArtifact, AgentToAgentComMessage, AgentToAgentComPart, AgentToAgentComTask, AgentToAgentComTaskState

INTERRUPT_RESPONSE_KEY = "interruptResponse"
INTERRUPTS_KEY = "interrupts"


class AgentToAgentComConverter:
    @staticmethod
    def message_to_prompt(message: AgentToAgentComMessage) -> str:
        chunks: list[str] = []
        for part in message.parts:
            if part.kind == "text" and part.text:
                chunks.append(part.text)
            elif part.kind == "data" and part.data is not None:
                chunks.append(json.dumps(part.data, default=str))
        return "\n".join(chunks).strip()

    @staticmethod
    def extract_interrupt_responses(message: AgentToAgentComMessage) -> list[dict[str, Any]] | None:
        responses: list[dict[str, Any]] = []
        for part in message.parts:
            if part.kind == "data" and isinstance(part.data, dict) and INTERRUPT_RESPONSE_KEY in part.data:
                item = part.data[INTERRUPT_RESPONSE_KEY]
                if isinstance(item, dict) and item.get("interruptId"):
                    responses.append(item)
        return responses or None

    @staticmethod
    def text_to_message(text: str, *, role: str = "user", context_id: str | None = None, task_id: str | None = None) -> AgentToAgentComMessage:
        return AgentToAgentComMessage(
            role=role,
            parts=[AgentToAgentComPart(kind="text", text=text)],
            context_id=context_id,
            task_id=task_id,
        )

    @staticmethod
    def task_to_agent_result(payload: dict[str, Any]) -> AgentResult:
        status_obj = payload.get("status") or {}
        state_val = str(status_obj.get("state") or AgentToAgentComTaskState.COMPLETED.value)
        texts: list[str] = []
        for art in payload.get("artifacts") or []:
            for part in art.get("parts") or []:
                if part.get("kind") == "text" and part.get("text"):
                    texts.append(str(part["text"]))
        if not texts and isinstance(status_obj.get("message"), dict):
            for part in status_obj["message"].get("parts") or []:
                if part.get("kind") == "text" and part.get("text"):
                    texts.append(str(part["text"]))
        if not texts and isinstance(payload.get("parts"), list):
            for part in payload["parts"]:
                if part.get("kind") == "text" and part.get("text"):
                    texts.append(str(part["text"]))
        mapped_status = "done" if state_val == AgentToAgentComTaskState.COMPLETED.value else state_val
        return AgentResult(
            status=mapped_status,
            text="\n".join(texts).strip(),
            steps=1,
            trace_summary={"agent_to_agent_com_task_state": state_val, "task_id": payload.get("id", "")},
        )
