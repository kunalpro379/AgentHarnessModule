from Agents.Prompts.template import PromptTemplate, PromptRef
from Agents.Prompts.registry import PromptRegistry
from Agents.Prompts.builder import PromptBuilder
from Agents.Prompts.PromptLoader import (
    PromptEntry,
    PromptLoader,
    list_library_prompts,
    load_library_prompt,
    register_prompt_loader_tools,
    search_library_prompts,
)

__all__ = [
    "PromptTemplate",
    "PromptRef",
    "PromptRegistry",
    "PromptBuilder",
    "PromptEntry",
    "PromptLoader",
    "list_library_prompts",
    "load_library_prompt",
    "register_prompt_loader_tools",
    "search_library_prompts",
]

from pathlib import Path

_INSTRUCTIONS_PATH = Path(__file__).with_name("SystemInstructions.md")


def load_instructions() -> str:
    return _INSTRUCTIONS_PATH.read_text(encoding="utf-8").strip()


def load_prompt(name: str) -> str:
    return (Path(__file__).with_name(name)).read_text(encoding="utf-8").strip()
