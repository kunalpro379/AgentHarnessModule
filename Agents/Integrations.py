"""Integration bridge for root Memory and ContextMgmt modules into HarnessAgents.Application."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

_ROOT_DIR = Path(__file__).resolve().parents[2]


def ensure_root_modules_on_path() -> Path:
    """Ensure the PentoMetz root directory is on sys.path for Memory & ContextMgmt imports."""
    root_str = str(_ROOT_DIR)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
    return _ROOT_DIR


def get_memory_module() -> Any:
    """Import and return the root Memory package."""
    ensure_root_modules_on_path()
    return importlib.import_module("Memory")


def get_context_mgmt_module() -> Any:
    """Import and return the root ContextMgmt package."""
    ensure_root_modules_on_path()
    return importlib.import_module("ContextMgmt")


def get_cognee_memory_engine(workspace: Any = None) -> Any:
    """Return a unified MemoryEngine with CogneeBridge + 7 cognitive memory tiers."""
    from Agents.Memory.Engine import MemoryEngine

    return MemoryEngine(workspace=workspace)


__all__ = [
    "ensure_root_modules_on_path",
    "get_memory_module",
    "get_context_mgmt_module",
    "get_cognee_memory_engine",
]
