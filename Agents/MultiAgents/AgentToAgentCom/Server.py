from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import uvicorn
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .Executor import AgentFactory, HarnessAgentToAgentComExecutor
from .Models import AgentToAgentComAgentCard, AgentToAgentComCapabilities, AgentToAgentComMessage, AgentToAgentComSkill

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness

_CARD_CONTEXT_ID = "__agent_card__"


class AgentToAgentComServer:
    def __init__(
        self,
        agent: "Harness" | None = None,
        *,
        agent_factory: AgentFactory | None = None,
        name: str = "HYPERFLOW Agent",
        description: str = "Autonomous coding and multi-agent Harness over AgentToAgentCom",
        host: str = "127.0.0.1",
        port: int = 9000,
        http_url: str | None = None,
        version: str = "1.0.0",
        skills: list[AgentToAgentComSkill] | None = None,
        max_contexts: int = HarnessAgentToAgentComExecutor.DEFAULT_MAX_CONTEXTS,
    ) -> None:
        if (agent is None) == (agent_factory is None):
            raise ValueError("Provide exactly one of 'agent' or 'agent_factory'.")
        self.host = host
        self.port = port
        self.version = version
        self.name = name
        self.description = description
        self.http_url = (http_url.rstrip("/") + "/") if http_url else f"http://{host}:{port}/"
        self._agent = agent
        self._agent_factory = agent_factory
        self._sample_agent: Any = agent
        self._skills = skills
        self.executor = HarnessAgentToAgentComExecutor(
            agent,
            agent_factory=agent_factory,
            max_contexts=max_contexts,
        )

    def _skills_from_tools(self) -> list[AgentToAgentComSkill]:
        if self._sample_agent is None and self._agent_factory is not None:
            self._sample_agent = self._agent_factory(_CARD_CONTEXT_ID)
        if self._sample_agent is None:
            return []
        skills: list[AgentToAgentComSkill] = []
        for schema in self._sample_agent.tools.schemas():
            fn = schema.get("function") or {}
            tool_name = str(fn.get("name") or "")
            if not tool_name:
                continue
            skills.append(
                AgentToAgentComSkill(
                    id=tool_name,
                    name=tool_name,
                    description=str(fn.get("description") or ""),
                    tags=["harness"],
                )
            )
        return skills

    @property
    def agent_skills(self) -> list[AgentToAgentComSkill]:
        return self._skills if self._skills is not None else self._skills_from_tools()

    @property
    def public_agent_card(self) -> AgentToAgentComAgentCard:
        return AgentToAgentComAgentCard(
            name=self.name,
            description=self.description,
            url=self.http_url,
            version=self.version,
            skills=self.agent_skills,
            capabilities=AgentToAgentComCapabilities(streaming=True),
        )

    def create_router(self, prefix: str = "") -> APIRouter:
        router = APIRouter(prefix=prefix)
        server = self

        @router.get("/.well-known/agent.json")
        @router.get("/agent_to_agent_com/card")
        def agent_card():
            return server.public_agent_card.to_dict()

        @router.post("/AgentToAgentCom")
        async def handle_rpc(request: Request):
            body = await request.json()
            rpc_id = body.get("id")
            method = str(body.get("method") or "message/send")
            params = body.get("params") or {}

            if method == "message/send":
                msg = AgentToAgentComMessage.from_dict(params.get("message") or {})
                task = server.executor.execute(msg)
                return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": task.to_dict()})

            if method == "message/stream":
                msg = AgentToAgentComMessage.from_dict(params.get("message") or {})

                def event_stream():
                    for event in server.executor.stream_execute(msg):
                        yield f"data: {json.dumps({'jsonrpc': '2.0', 'id': rpc_id, 'result': event})}\n\n"

                return StreamingResponse(event_stream(), media_type="text/event-stream")

            if method == "tasks/get":
                task_id = str(params.get("id") or params.get("taskId") or "")
                task = server.executor.get_task(task_id)
                if task is None:
                    return JSONResponse(
                        {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32001, "message": "Task not found"}},
                        status_code=404,
                    )
                return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": task.to_dict()})

            if method == "tasks/cancel":
                task_id = str(params.get("id") or params.get("taskId") or "")
                task = server.executor.cancel_task(task_id)
                if task is None:
                    return JSONResponse(
                        {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32001, "message": "Task not found"}},
                        status_code=404,
                    )
                return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": task.to_dict()})

            return JSONResponse(
                {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": f"Unknown method {method}"}},
                status_code=400,
            )

        return router

    def to_fastapi_app(self) -> FastAPI:
        app = FastAPI(title=self.name, version=self.version)
        app.include_router(self.create_router())
        return app

    def serve(self, host: str | None = None, port: int | None = None, **kwargs: Any) -> None:
        target_host = host or self.host
        target_port = port or self.port
        uvicorn.run(self.to_fastapi_app(), host=target_host, port=target_port, **kwargs)
