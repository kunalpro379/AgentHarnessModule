"""Flows: named, locked ways of working. Each use case owns its FlowSpec (Usecases/<Name>/flow.py) and registers it;
this module only defines the shape and the registry, so adding a flow never touches the controls code.

A flow limits which tools the agent may use, can require an order (step 2 only after step 1), and adds a directive to
the prompt. With `strict_flow` on (the default) the tool gate enforces all three, so the agent cannot wander.
"""
from __future__ import annotations

import fnmatch
import threading
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class FlowStep:
    id: str
    label: str
    tools: Tuple[str, ...]                 # fnmatch patterns; any one successful call completes the step
    required: bool = True
    hint: str = ""


@dataclass(frozen=True)
class FlowSpec:
    id: str
    label: str
    description: str
    directive: str                         # what the agent must do, in the flow's own words
    steps: Tuple[FlowStep, ...] = ()
    extra_tools: Tuple[str, ...] = ()      # allowed in addition to the step tools
    allow_all: bool = False                # True: no tool restriction (free chat)
    ordered: bool = False                  # True: a step's tools unlock only after the earlier required steps are done
    requires: Tuple[str, ...] = ()         # any-of platform capabilities; empty = open to everyone
    allow_web: bool = True
    allow_browser: bool = True
    icon: str = "sparkles"
    order: int = 100

    def patterns(self) -> List[str]:
        out: List[str] = list(self.extra_tools)
        for s in self.steps:
            out.extend(s.tools)
        return out

    def allows(self, tool: str) -> bool:
        return self.allow_all or any(fnmatch.fnmatchcase(tool, p) for p in self.patterns())

    def step_of(self, tool: str) -> Optional[int]:
        for i, s in enumerate(self.steps):
            if any(fnmatch.fnmatchcase(tool, p) for p in s.tools):
                return i
        return None


class FlowRegistry:
    def __init__(self) -> None:
        self._flows: Dict[str, FlowSpec] = {}
        self._lock = threading.Lock()

    def register(self, flow: FlowSpec) -> FlowSpec:
        with self._lock:
            self._flows[flow.id] = flow
        return flow

    def get(self, flow_id: str) -> Optional[FlowSpec]:
        return self._flows.get(flow_id)

    def ids(self) -> List[str]:
        return list(self._flows)

    def all(self) -> List[FlowSpec]:
        return sorted(self._flows.values(), key=lambda f: (f.order, f.label))

    def __len__(self) -> int:
        return len(self._flows)


FLOWS = FlowRegistry()


def is_granted(capabilities: Optional[Iterable[str]], platform_scope: bool, needed: Tuple[str, ...]) -> bool:
    """Same rule the tool factory uses: no capability list = everything; platform scope = everything."""
    if not needed or capabilities is None or platform_scope:
        return True
    have = set(capabilities)
    return any(c in have for c in needed)
