from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any, Literal

import httpx

from Agents.Agents.AgentResult import AgentResult
from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolOutput

from .Converters import AgentToAgentComConverter
from .Models import AgentToAgentComAgentCard, AgentToAgentComMessage

if TYPE_CHECKING:
    from Agents.Tools.Registry import ToolRegistry


class AgentToAgentComClientError(RuntimeError):
    pass


class AgentToAgentComAgent:
    def __init__(
        self,
        endpoint: str,
        *,
        name: str | None = None,
        description: str | None = None,
        timeout: float = 120.0,
        headers: dict[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.name = name
        self.description = description
        self.timeout = timeout
        self.headers = dict(headers or {})
        self._transport = transport
        self._agent_card: AgentToAgentComAgentCard | None = None

    def _is_async_transport(self) -> bool:
        return self._transport is not None and not hasattr(self._transport, "handle_request")

    def _get_json(self, url: str) -> dict[str, Any]:
        if self._is_async_transport():
            async def run() -> dict[str, Any]:
                async with httpx.AsyncClient(
                    timeout=self.timeout, headers=self.headers, transport=self._transport
                ) as client:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    return resp.json()
            return asyncio.run(run())
        with httpx.Client(timeout=self.timeout, headers=self.headers, transport=self._transport) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.json()

    def _post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self._is_async_transport():
            async def run() -> dict[str, Any]:
                async with httpx.AsyncClient(
                    timeout=self.timeout, headers=self.headers, transport=self._transport
                ) as client:
                    resp = await client.post(url, json=payload)
                    resp.raise_for_status()
                    return resp.json()
            return asyncio.run(run())
        with httpx.Client(timeout=self.timeout, headers=self.headers, transport=self._transport) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()

    def get_agent_card(self, force_refresh: bool = False) -> AgentToAgentComAgentCard:
        if self._agent_card is not None and not force_refresh:
            return self._agent_card
        card = AgentToAgentComAgentCard.from_dict(self._get_json(f"{self.endpoint}/.well-known/agent.json"))
        self._agent_card = card
        if not self.name:
            self.name = card.name
        if not self.description:
            self.description = card.description
        return card

    def send_message(self, prompt: str, *, context_id: str | None = None) -> AgentResult:
        if not prompt or not prompt.strip():
            raise ValueError("prompt is required for AgentToAgentComAgent")
        message = AgentToAgentComConverter.text_to_message(prompt, role="user", context_id=context_id)
        rpc = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex,
            "method": "message/send",
            "params": {"message": message.to_dict()},
        }
        body = self._post_json(f"{self.endpoint}/AgentToAgentCom", rpc)
        if "error" in body:
            raise AgentToAgentComClientError(body["error"].get("message", "AgentToAgentCom RPC error"))
        return AgentToAgentComConverter.task_to_agent_result(body.get("result") or {})

    def stream_message(self, prompt: str, *, context_id: str | None = None) -> Iterator[dict[str, Any]]:
        message = AgentToAgentComConverter.text_to_message(prompt, role="user", context_id=context_id)
        rpc = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex,
            "method": "message/stream",
            "params": {"message": message.to_dict()},
        }
        if self._is_async_transport():
            async def collect() -> list[dict[str, Any]]:
                items: list[dict[str, Any]] = []
                async with httpx.AsyncClient(
                    timeout=self.timeout, headers=self.headers, transport=self._transport
                ) as client:
                    async with client.stream("POST", f"{self.endpoint}/AgentToAgentCom", json=rpc) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            if not line or not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if raw:
                                items.append(json.loads(raw))
                return items
            for item in asyncio.run(collect()):
                yield item
            return
        with httpx.Client(timeout=self.timeout, headers=self.headers, transport=self._transport) as client:
            with client.stream("POST", f"{self.endpoint}/AgentToAgentCom", json=rpc) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if not raw:
                        continue
                    yield json.loads(raw)

    def get_task(self, task_id: str) -> dict[str, Any]:
        rpc = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex,
            "method": "tasks/get",
            "params": {"id": task_id},
        }
        return self._post_json(f"{self.endpoint}/AgentToAgentCom", rpc).get("result") or {}

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        rpc = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex,
            "method": "tasks/cancel",
            "params": {"id": task_id},
        }
        return self._post_json(f"{self.endpoint}/AgentToAgentCom", rpc).get("result") or {}

    def run(self, prompt: str) -> AgentResult:
        return self.send_message(prompt)

    def __call__(self, prompt: str) -> AgentResult:
        return self.send_message(prompt)


def make_agent_to_agent_com_client(
    *,
    allowed_endpoints: list[str],
    name: str = "agent_to_agent_com_client",
    headers: dict[str, str] | None = None,
    event_emitter: Callable[[str, dict[str, Any]], None] | None = None,
) -> Callable[..., ToolOutput]:
    if not allowed_endpoints:
        raise ValueError("allowed_endpoints must contain at least one endpoint")
    normalized = {ep.rstrip("/"): ep.rstrip("/") for ep in allowed_endpoints if ep and ep.strip()}
    if not normalized:
        raise ValueError("allowed_endpoints must contain at least one non-empty URL")

    def agent_to_agent_com_client(
        operation: Literal["discover", "send_message"],
        endpoint: str,
        message: str = "",
    ) -> ToolOutput:
        """Interact with a remote AgentToAgentCom-protocol agent on an allowlisted endpoint.

        Args:
            operation: Either 'discover' to read the remote AgentCard or 'send_message' to invoke the agent.
            endpoint: Base URL of the permitted remote AgentToAgentCom agent.
            message: Prompt text to send when operation is 'send_message'.
        """
        target = endpoint.rstrip("/")
        if target not in normalized:
            return ToolOutput(
                f"Endpoint '{endpoint}' is not permitted. Allowed: {sorted(normalized)}",
                is_error=True,
            )
        agent = AgentToAgentComAgent(target, headers=headers)
        if event_emitter is not None:
            event_emitter(
                "multiagent_event",
                {
                    "orchestrator": "agent_to_agent_com",
                    "kind": "remote_call",
                    "node_id": target,
                    "name": target,
                    "status": "executing",
                    "detail": operation,
                },
            )
        try:
            if operation == "discover":
                card = agent.get_agent_card()
                payload = card.to_dict()
                if event_emitter is not None:
                    event_emitter(
                        "multiagent_event",
                        {
                            "orchestrator": "agent_to_agent_com",
                            "kind": "remote_call",
                            "node_id": target,
                            "name": card.name or target,
                            "status": "completed",
                            "result_preview": card.description[:200],
                        },
                    )
                return ToolOutput(json.dumps(payload, indent=2))
            if not message.strip():
                return ToolOutput("'message' is required for send_message", is_error=True)
            result = agent.send_message(message)
            if event_emitter is not None:
                event_emitter(
                    "multiagent_event",
                    {
                        "orchestrator": "agent_to_agent_com",
                        "kind": "remote_call",
                        "node_id": target,
                        "name": agent.name or target,
                        "status": "completed" if result.status in ("done", "completed") else "failed",
                        "result_preview": result.text[:250],
                    },
                )
            return ToolOutput(
                json.dumps(
                    {"status": result.status, "text": result.text, "trace": result.trace_summary},
                    indent=2,
                ),
                is_error=result.status not in ("done", "completed"),
            )
        except Exception as exc:
            if event_emitter is not None:
                event_emitter(
                    "multiagent_event",
                    {
                        "orchestrator": "agent_to_agent_com",
                        "kind": "remote_call",
                        "node_id": target,
                        "name": target,
                        "status": "failed",
                        "result_preview": str(exc)[:200],
                    },
                )
            return ToolOutput(f"agent_to_agent_com error for {target}: {exc}", is_error=True)

    agent_to_agent_com_client.__name__ = name
    return agent_to_agent_com_client


def register_agent_to_agent_com_client_tool(
    tool_registry: "ToolRegistry",
    allowed_endpoints: list[str],
    *,
    name: str = "agent_to_agent_com_client",
    event_emitter: Callable[[str, dict[str, Any]], None] | None = None,
) -> None:
    tool_fn = make_agent_to_agent_com_client(
        allowed_endpoints=allowed_endpoints,
        name=name,
        event_emitter=event_emitter,
    )
    tool_registry.register(tool_fn, name=name, risk=Risk.WORKSPACE_WRITE)
