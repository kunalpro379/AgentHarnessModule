from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from Agents.ContextMgmt.HarnessTree import HarnessTree
from ..Config.SweepConfig import SweepConfig
from ..Evidence.EvidenceBuilder import EvidenceBuilder, RolloutView
from ..Prompts.PromptCatalog import load
from .ProposalValidator import ProposalValidator
from .StageResult import ModeResult, StageResult


class ProposalEngine:
    """Executes Propose -> Probe -> Compose across the full .agents/ harness tree."""

    def __init__(self, config: SweepConfig, improver, selector, tree: Optional[HarnessTree] = None):
        self.config = config
        self.improver = improver
        self.selector = selector
        self.tree = tree or HarnessTree()
        self.validator = ProposalValidator()
        self.evidence = EvidenceBuilder(config.run_root / "evidence")

    def propose_stage(
        self,
        dimension: str,
        task,
        base: list[RolloutView],
        harness_dir: Path,
        label: str,
        library_dir: Path | None = None,
        pool: list[tuple[str, Path, RolloutView | None]] | None = None,
        decisions: dict[str, str] | None = None,
    ) -> StageResult:
        context = self.evidence.build_task(
            task.task_id, task.instruction, base, harness_dir, library_dir, pool, decisions
        )
        mission = load("HarnessPropose.md").format(
            dimension=dimension, task=task.instruction, evidence=context
        )
        reply = self.improver.call(mission, context, label)
        edited_dir = context / "harness"
        file_map = self.tree.collect_editable_files(edited_dir)
        errors = self.validator.validate(file_map)
        if errors:
            return StageResult(label, dimension, fallback=True, error="; ".join(errors), tree=file_map)
        if not reply.edited:
            return StageResult(
                label,
                dimension,
                fallback=True,
                error="proposer returned no file edits",
                notes=self.validator.notes(reply.text or ""),
                tree=file_map,
            )
        return StageResult(label, dimension, self.validator.notes(reply.text or ""), tree=file_map)

    def _write_tree(self, stage: StageResult) -> Path:
        destination = self.config.run_root / "harnesses" / stage.label
        destination.mkdir(parents=True, exist_ok=True)
        for rel, content in stage.tree.items():
            if not HarnessTree.is_safe_rel_path(rel):
                continue
            target = destination / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return destination

    def run_parallel(
        self,
        task,
        base: list[RolloutView],
        base_dir: Path,
        library_dir: Path | None = None,
        probe_fn: Optional[Callable[[object, Path, str], RolloutView]] = None,
    ) -> ModeResult:
        result = ModeResult("parallel", task.task_id)
        dimensions = [("INV", "InvariantProcedure"), ("DOM", "DomainKnowledge")]
        with ThreadPoolExecutor(max_workers=min(2, self.config.k)) as pool:
            futures = [
                pool.submit(
                    self.propose_stage,
                    dimension,
                    task,
                    base,
                    base_dir,
                    f"{dimension.lower()}{index}",
                    library_dir,
                )
                for index in range(1, self.config.k + 1)
                for dimension, _ in dimensions
            ]
            stages = [future.result() for future in futures]
        result.stages.extend(stages)

        # PROBE stage: execute each proposed candidate so Compose sees real trajectories
        candidates = []
        for stage in stages:
            candidate_dir = self._write_tree(stage)
            probed_view = None
            if callable(probe_fn) and not stage.fallback:
                try:
                    probed_view = probe_fn(task, candidate_dir, stage.label)
                except Exception:
                    probed_view = None
            candidates.append((stage.label, candidate_dir, probed_view))

        # COMPOSE stage
        compositions = []
        for index in range(1, self.config.k + 1):
            stage = self.propose_stage(
                "AGG",
                task,
                base,
                base_dir,
                f"agg{index}",
                library_dir,
                candidates,
                {item.label: item.notes for item in stages},
            )
            self._write_tree(stage)
            compositions.append(stage)
            result.stages.append(stage)
        result.finals = [stage.label for stage in compositions]
        return result

    def run_sequential(
        self,
        task,
        base: list[RolloutView],
        base_dir: Path,
        library_dir: Path | None = None,
        probe_fn: Optional[Callable[[object, Path, str], RolloutView]] = None,
    ) -> ModeResult:
        result = ModeResult("sequential", task.task_id)
        current_dir = base_dir
        history = []
        for round_index in range(1, self.config.k + 1):
            stages = [
                self.propose_stage(
                    dimension,
                    task,
                    base,
                    current_dir,
                    f"{dimension.lower()}{round_index}",
                    library_dir,
                    history,
                )
                for dimension in ("INV", "DOM")
            ]
            result.stages.extend(stages)

            round_candidates = []
            for stage in stages:
                cand_dir = self._write_tree(stage)
                probed = None
                if callable(probe_fn) and not stage.fallback:
                    try:
                        probed = probe_fn(task, cand_dir, stage.label)
                    except Exception:
                        probed = None
                round_candidates.append((stage.label, cand_dir, probed))

            current_candidates = history + round_candidates
            composed = self.propose_stage(
                "COMPOSE",
                task,
                base,
                current_dir,
                f"c{round_index}",
                library_dir,
                current_candidates,
                {stage.label: stage.notes for stage in result.stages},
            )
            result.stages.append(composed)
            current_dir = self._write_tree(composed)
            composed_probe = None
            if callable(probe_fn) and not composed.fallback:
                try:
                    composed_probe = probe_fn(task, current_dir, composed.label)
                except Exception:
                    composed_probe = None
            history = current_candidates + [(composed.label, current_dir, composed_probe)]

        result.finals = [f"c{index}" for index in range(1, self.config.k + 1)]
        return result
