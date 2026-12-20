from __future__ import annotations

import json
from pathlib import Path

from Agents.Agents.AgentConfig import AgentConfig

from Agents.Benchmarks.BenchmarkAdapter import BenchmarkAdapter


class SweepConfig:
    def __init__(self, benchmark: BenchmarkAdapter, workspace: Path, output_root: Path,
                 k: int = 1, mode: str = "parallel", seed: int | None = None,
                 agent_config: AgentConfig | None = None):
        if benchmark.name not in {"jobbench", "workbuddy", "harveylab", "session"}:
            raise ValueError("unsupported benchmark")
        if mode not in {"parallel", "sequential"}:
            raise ValueError("mode must be parallel or sequential")
        if k < 1:
            raise ValueError("k must be positive")
        self.benchmark = benchmark
        self.workspace = workspace.resolve()
        self.output_root = output_root.resolve()
        self.k = k
        self.mode = mode
        self.seed = seed
        self.agent_config = agent_config or AgentConfig()

    @property
    def namespace(self) -> str:
        suffix = f"-s{self.seed}" if self.seed is not None else ""
        return f"{self.benchmark.name}-{self.mode}-k{self.k}{suffix}"

    @property
    def run_root(self) -> Path:
        return self.output_root / "runs" / self.namespace

    @property
    def library_root(self) -> Path:
        return self.output_root / "library" / self.benchmark.name / self.namespace

    @property
    def memory_path(self) -> Path:
        return self.output_root / "memory" / "adaptation.json"

    def save(self) -> Path:
        path = self.run_root / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "benchmark": self.benchmark.name,
            "namespace": self.namespace,
            "k": self.k,
            "mode": self.mode,
            "seed": self.seed,
            "agent_config": self.agent_config.__dict__,
        }
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path
