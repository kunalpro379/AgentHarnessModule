from __future__ import annotations

from pathlib import Path

from Agents.LLM.Model import ModelProvider

from .BenchmarkAdapter import BenchmarkAdapter
from .GenericBenchmarkAdapter import GenericBenchmarkAdapter


class BenchmarkFactory:
    @staticmethod
    def create(name: str, dataset_root: Path, workspace: Path,
               solver_model: ModelProvider, judge_model: ModelProvider | None = None
               ) -> BenchmarkAdapter:
        return GenericBenchmarkAdapter(name, dataset_root, workspace, solver_model, judge_model)
