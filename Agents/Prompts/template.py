"""Prompt templates — jinja2-style variables + sections + partials.

A PromptTemplate renders the final message list for an LLM call.
Sections: system / instructions / context(rag) / memory / history / input.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class PromptRef(BaseModel):
    """Reference to a registered or file-based template."""

    key: str | None = None               # PromptRegistry key
    path: str | None = None              # filesystem path
    inline: str | None = None            # literal template text


@dataclass
class PromptTemplate:
    """Compiled template with named sections."""

    name: str
    system: str = ""
    user: str = ""
    sections: dict[str, str] = field(default_factory=dict)  # extra named blocks
    engine: str = "jinja2"               # jinja2 | fstring | mustache
    strict: bool = True                  # error on missing vars

    def render(self, **vars: Any) -> dict[str, Any]:
        """Returns {'system': ..., 'user': ..., 'messages': [...]}."""
        ...

    @classmethod
    def from_file(cls, path: str | Path, name: str | None = None) -> "PromptTemplate":
        ...

    @classmethod
    def from_string(cls, text: str, name: str = "inline") -> "PromptTemplate":
        ...


class MessageTemplate(PromptTemplate):
    """Multi-message variant: list of {role, content} templates."""

    messages: list[dict[str, str]] = field(default_factory=list)
