from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

from .AgentToAgentCom.Client import AgentToAgentComAgent
from ._child import build_child_harness, child_background_settings

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness
    from Agents.Tools.Registry import ToolRegistry


@dataclass
class AgentCard:
    name: str
    role: str = ""
    description: str = ""
    skills: list[str] = field(default_factory=list)
    max_steps: int = 15
    endpoint: str = ""
    transport: Any = None


class AgentNetwork:
    def __init__(self, parent: "Harness", agents: dict[str, Any] | None = None) -> None:
        self.parent = parent
        self.cards: dict[str, AgentCard] = {}
        self._agents: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._history: dict[str, list[dict[str, Any]]] = {}
        for name, spec in (agents or {}).items():
            self.register_agent(name, spec)

    def register_agent(self, name: str, spec: dict[str, Any] | str) -> AgentCard:
        if isinstance(spec, str):
            spec = {"role": spec}
        spec = dict(spec or {})
        card = AgentCard(
            name=name,
            role=str(spec.get("role") or name),
            description=str(spec.get("description") or spec.get("role") or name),
            skills=list(spec.get("skills") or []),
            max_steps=int(spec.get("max_steps") or 15),
            endpoint=str(spec.get("endpoint") or ""),
            transport=spec.get("transport"),
        )
        self.cards[name] = card
        return card

    def register_remote_agent(
        self,
        name: str,
        endpoint: str,
        *,
        role: str = "",
        description: str = "",
        transport: Any = None,
    ) -> AgentCard:
        return self.register_agent(
            name,
            {
                "role": role or name,
                "description": description or f"Remote agent-to-agent-com endpoint at {endpoint}",
                "endpoint": endpoint,
                "transport": transport,
            },
        )

    def card(self, name: str) -> AgentCard | None:
        return self.cards.get(name)

    def directory(self) -> list[dict[str, Any]]:
        return [
            {
                "name": c.name,
                "role": c.role,
                "description": c.description,
                "skills": c.skills,
                "endpoint": c.endpoint or "in-process",
            }
            for c in self.cards.values()
        ]

    def history(self, name: str | None = None) -> dict[str, list[dict[str, Any]]] | list[dict[str, Any]]:
        if name is not None:
            return list(self._history.get(name, []))
        return dict(self._history)

    def _get_agent(self, name: str) -> Any:
        with self._lock:
            agent = self._agents.get(name)
            if agent is not None:
                return agent
        card = self.cards.get(name)
        if card is None:
            return None
        if card.endpoint:
            remote = AgentToAgentComAgent(
                card.endpoint,
                name=card.name,
                description=card.description,
                transport=card.transport,
            )
            with self._lock:
                self._agents[name] = remote
            return remote
        from Agents.MultiAgents.Delegate import delegate_tools

        bg = child_background_settings(self.parent)
        tools = delegate_tools()
        agent = build_child_harness(
            self.parent,
            tools=tools,
            max_steps=card.max_steps,
            background_engine=bg["engine"],
            background_depth=bg["depth"],
            background_max_depth=bg["max_depth"],
            background_agent_max_steps=bg["agent_max_steps"],
            background_owner=f"{bg['owner']}/agent_to_agent_com/{name}" if bg["owner"] else f"agent_to_agent_com/{name}",
        )
        with self._lock:
            self._agents[name] = agent
        return agent

    def send(self, to_agent: str, message: str, context: dict[str, Any] | None = None) -> str:
        agent = self._get_agent(to_agent)
        if agent is None:
            available = ", ".join(self.cards) or "(none registered)"
            return f"Unknown agent '{to_agent}'. Available agents: {available}"
        card = self.cards[to_agent]
        prompt_parts = []
        if context:
            prompt_parts.append("Context:\n" + json.dumps(context, indent=2, default=str))
        if not card.endpoint:
            prompt_parts.append(f"You are {card.name} ({card.role}). {card.description}")
            if card.skills:
                prompt_parts.append("Skills: " + ", ".join(card.skills))
        prompt_parts.append(f"Message: {message}" if not card.endpoint else message)
        prompt = "\n\n".join(prompt_parts)
        self.parent._emit(
            "multiagent_event",
            {
                "orchestrator": "agent_to_agent_com",
                "kind": "message",
                "node_id": to_agent,
                "name": card.role or to_agent,
                "status": "executing",
                "detail": message[:200],
            },
        )
        try:
            result = agent.run(prompt)
        except Exception as error:
            self.parent._emit(
                "multiagent_event",
                {
                    "orchestrator": "agent_to_agent_com",
                    "kind": "message",
                    "node_id": to_agent,
                    "name": card.role or to_agent,
                    "status": "failed",
                    "detail": str(error)[:200],
                },
            )
            return f"Error messaging agent '{to_agent}': {error}"
        text = (result.text or "").strip() or "(no reply)"
        self._history.setdefault(to_agent, []).append({"direction": "in", "message": message, "reply": text})
        self.parent._emit(
            "multiagent_event",
            {
                "orchestrator": "agent_to_agent_com",
                "kind": "message",
                "node_id": to_agent,
                "name": card.role or to_agent,
                "status": "completed",
                "result_preview": text[:300],
            },
        )
        return f"[{to_agent} replied]\n{text}"


def register_network_tools(
    tool_registry: "ToolRegistry",
    parent: "Harness",
    agents: dict[str, Any] | None = None,
) -> AgentNetwork:
    network = AgentNetwork(parent, agents)

    def agent_directory() -> ToolOutput:
        """List the registered agents available for agent-to-agent messaging."""
        return ToolOutput(json.dumps(network.directory(), indent=2))

    def message_agent(agent: str, message: str) -> ToolOutput:
        """Send a message to a named agent and get its reply.

        Args:
            agent: Target agent name from agent_directory.
            message: The message or task to send.
        """
        if not agent.strip() or not message.strip():
            return ToolOutput("agent and message must not be empty", is_error=True)
        return ToolOutput(network.send(agent.strip(), message))

    tool_registry.register(agent_directory, name="agent_directory", risk=Risk.READ)
    tool_registry.register(message_agent, name="message_agent", risk=Risk.WORKSPACE_WRITE)
    return network
