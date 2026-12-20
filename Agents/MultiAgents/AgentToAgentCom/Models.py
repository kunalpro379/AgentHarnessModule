from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class AgentToAgentComTaskState(str, Enum):
    SUBMITTED = "submitted"
    WORKING = "working"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    INPUT_REQUIRED = "input_required"


@dataclass
class AgentToAgentComSkill:
    id: str
    name: str
    description: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentToAgentComSkill":
        return cls(
            id=str(data.get("id") or data.get("name") or ""),
            name=str(data.get("name") or data.get("id") or ""),
            description=str(data.get("description") or ""),
            tags=list(data.get("tags") or []),
        )


@dataclass
class AgentToAgentComCapabilities:
    streaming: bool = True
    push_notifications: bool = False
    state_transition_history: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "streaming": self.streaming,
            "pushNotifications": self.push_notifications,
            "stateTransitionHistory": self.state_transition_history,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AgentToAgentComCapabilities":
        raw = data or {}
        return cls(
            streaming=bool(raw.get("streaming", True)),
            push_notifications=bool(raw.get("pushNotifications", False)),
            state_transition_history=bool(raw.get("stateTransitionHistory", True)),
        )


@dataclass
class AgentToAgentComAgentCard:
    name: str
    description: str
    url: str
    version: str = "1.0.0"
    skills: list[AgentToAgentComSkill] = field(default_factory=list)
    capabilities: AgentToAgentComCapabilities = field(default_factory=AgentToAgentComCapabilities)
    default_input_modes: list[str] = field(default_factory=lambda: ["text"])
    default_output_modes: list[str] = field(default_factory=lambda: ["text"])

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "url": self.url,
            "version": self.version,
            "skills": [s.to_dict() for s in self.skills],
            "capabilities": self.capabilities.to_dict(),
            "defaultInputModes": list(self.default_input_modes),
            "defaultOutputModes": list(self.default_output_modes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentToAgentComAgentCard":
        return cls(
            name=str(data.get("name") or ""),
            description=str(data.get("description") or ""),
            url=str(data.get("url") or ""),
            version=str(data.get("version") or "1.0.0"),
            skills=[AgentToAgentComSkill.from_dict(s) for s in (data.get("skills") or [])],
            capabilities=AgentToAgentComCapabilities.from_dict(data.get("capabilities")),
            default_input_modes=list(data.get("defaultInputModes") or ["text"]),
            default_output_modes=list(data.get("defaultOutputModes") or ["text"]),
        )


@dataclass
class AgentToAgentComPart:
    kind: str = "text"
    text: str | None = None
    data: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        if self.kind == "data":
            return {"kind": "data", "data": self.data or {}}
        return {"kind": "text", "text": self.text or ""}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AgentToAgentComPart":
        kind = str(raw.get("kind") or ("data" if "data" in raw else "text"))
        if kind == "data":
            return cls(kind="data", data=dict(raw.get("data") or {}))
        return cls(kind="text", text=str(raw.get("text") or ""))


@dataclass
class AgentToAgentComMessage:
    role: str
    parts: list[AgentToAgentComPart] = field(default_factory=list)
    message_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    context_id: str | None = None
    task_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "role": self.role,
            "parts": [p.to_dict() for p in self.parts],
            "messageId": self.message_id,
        }
        if self.context_id:
            payload["contextId"] = self.context_id
        if self.task_id:
            payload["taskId"] = self.task_id
        return payload

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AgentToAgentComMessage":
        return cls(
            role=str(raw.get("role") or "user"),
            parts=[AgentToAgentComPart.from_dict(p) for p in (raw.get("parts") or [])],
            message_id=str(raw.get("messageId") or uuid.uuid4().hex),
            context_id=raw.get("contextId"),
            task_id=raw.get("taskId"),
        )


@dataclass
class AgentToAgentComTaskStatus:
    state: AgentToAgentComTaskState = AgentToAgentComTaskState.SUBMITTED
    message: AgentToAgentComMessage | None = None
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "state": self.state.value,
            "timestamp": self.timestamp,
        }
        if self.message is not None:
            payload["message"] = self.message.to_dict()
        return payload


@dataclass
class AgentToAgentComArtifact:
    artifact_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = "agent_response"
    parts: list[AgentToAgentComPart] = field(default_factory=list)
    append: bool = False
    last_chunk: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifactId": self.artifact_id,
            "name": self.name,
            "parts": [p.to_dict() for p in self.parts],
            "append": self.append,
            "lastChunk": self.last_chunk,
        }


@dataclass
class AgentToAgentComTask:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    context_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: AgentToAgentComTaskStatus = field(default_factory=AgentToAgentComTaskStatus)
    artifacts: list[AgentToAgentComArtifact] = field(default_factory=list)
    history: list[AgentToAgentComMessage] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "contextId": self.context_id,
            "status": self.status.to_dict(),
            "artifacts": [a.to_dict() for a in self.artifacts],
            "history": [m.to_dict() for m in self.history],
        }


class InMemoryAgentToAgentComTaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, AgentToAgentComTask] = {}
        self._lock = threading.Lock()

    def save(self, task: AgentToAgentComTask) -> None:
        with self._lock:
            self._tasks[task.id] = task

    def get(self, task_id: str) -> AgentToAgentComTask | None:
        with self._lock:
            return self._tasks.get(task_id)

    def list(self) -> list[AgentToAgentComTask]:
        with self._lock:
            return list(self._tasks.values())
