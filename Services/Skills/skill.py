"""Skill — a packaged capability bundle.

A skill = prompt fragment + tool allow-list + optional policy + metadata.
Skills are composable: an agent can attach many; they contribute prompt
sections and restrict/extend tools.

On-disk layout (SkillLoader convention):
    skills/<name>/
        SKILL.md          # front-matter (name, description, tools) + prompt body
        tools.py          # optional python tools auto-registered
        manifest.yaml     # optional structured manifest
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field


class SkillManifest(BaseModel):
    name: str
    version: str = "0.1.0"
    description: str = ""
    author: str | None = None
    tools: list[str] = Field(default_factory=list)      # required tool keys
    provides_tools: list[str] = Field(default_factory=list)  # tool keys it registers
    prompt_section: str | None = None                   # injected into system prompt
    config_schema: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


@dataclass
class Skill:
    manifest: SkillManifest
    prompt_template: Any | None = None      # resolved PromptTemplate
    tools: list[Any] = field(default_factory=list)       # Tool objects to register
    source_path: str | None = None

    def apply_to(self, agent_builder: Any) -> None:
        """Attach this skill's tools + prompt section to an AgentBuilder."""
        ...
