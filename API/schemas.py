"""Pydantic request/response schemas for the REST API.

Mirror the SDK types but strict + versioned (/v1).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


# ---- agents ---------------------------------------------------------------

class CreateAgentRequest(BaseModel):
    config: dict[str, Any]                     # AgentConfig-shaped dict


class AgentResponse(BaseModel):
    id: str
    name: str
    pattern: str
    model: str
    status: str = "active"


class RunAgentRequest(BaseModel):
    input: str | dict[str, Any]
    stream: bool = False
    mode: Literal["team", "direct"] = "direct"


class RunAgentResponse(BaseModel):
    run_id: str
    output: Any = None
    iterations: int = 0
    usage: dict[str, Any] = Field(default_factory=dict)


# ---- workflows --------------------------------------------------------------

class CreateWorkflowRequest(BaseModel):
    graph: dict[str, Any]                      # WorkflowGraph.to_dict()


class RunWorkflowRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)
    resume_from_checkpoint: str | None = None


class WorkflowRunResponse(BaseModel):
    run_id: str
    status: str                                # succeeded | failed | waiting_human
    state: dict[str, Any]
    checkpoint_id: str | None = None


class ResumeRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


# ---- misc ---------------------------------------------------------------------

class SkillSummary(BaseModel):
    name: str
    version: str
    description: str
    tags: list[str] = Field(default_factory=list)


class MCPServerRequest(BaseModel):
    attachment: dict[str, Any]                 # MCPAttachment-shaped


class IngestRequest(BaseModel):
    source: str                                # text | file_path | url
    collection: str
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---- agent builder ----------------------------------------------------------

class BuildAgentRequest(BaseModel):
    """AgentVerseConfig-shaped dict — everything is optional."""
    config: dict[str, Any] = Field(default_factory=dict)
    run_harness: bool = True                   # False: resolve config only


class BuildAgentResponse(BaseModel):
    name: str
    workspace: str
    roster: dict[str, Any] = Field(default_factory=dict)
    patterns: list[str] = Field(default_factory=list)
    swarm_run_id: str | None = None
    harness_started: bool = False


class PatternCatalogResponse(BaseModel):
    groups: dict[str, list[str]]


# ---- swarms -----------------------------------------------------------------

class SwarmLaunchRequest(BaseModel):
    yaml_path: str | None = None
    yaml_text: str | None = None
    project: str | None = None
    max_agents: int = 8
    max_total_tokens: int = 2_000_000


class SwarmRunResponse(BaseModel):
    run_id: str


class SwarmSummaryResponse(BaseModel):
    id: str
    state: str
    outcome: str | None = None
    agents: list[dict[str, Any]] = Field(default_factory=list)
    url: str | None = None
