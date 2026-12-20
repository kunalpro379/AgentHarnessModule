from __future__ import annotations

from Agents.Agents.DesignPatterns.collaborative.chaining import ChainPipeline
from Agents.Agents.DesignPatterns.collaborative.debate import DebatePanel
from Agents.Agents.DesignPatterns.collaborative.orchestrator_workers import OrchestratorWorkers
from Agents.Agents.DesignPatterns.collaborative.parallelization import ParallelRunner
from Agents.Agents.DesignPatterns.collaborative.routing import IntentRouter

__all__ = [
    "ChainPipeline",
    "IntentRouter",
    "OrchestratorWorkers",
    "ParallelRunner",
    "DebatePanel",
]
