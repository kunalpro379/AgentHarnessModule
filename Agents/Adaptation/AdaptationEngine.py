from __future__ import annotations

from pathlib import Path
from typing import Optional

from Agents.ContextMgmt.HarnessTree import HarnessTree
from Agents.Memory.AdaptationMemory import AdaptationMemoryBridge

from .Config.SweepConfig import SweepConfig
from .Evidence.EvidenceBuilder import RolloutView
from .Ledger.RunLedger import RunLedger
from .Library.ExperienceLibrary import ExperienceLibrary
from .Library.PromotionManager import PromotionManager
from .Proposals.ModelProposer import ModelProposer
from .Proposals.ProposalEngine import ProposalEngine
from .Reporting.ReportRenderer import ReportRenderer, SummaryRow
from .RolloutExecutor import RolloutExecutor
from .Selection.SelectionEngine import SelectionEngine


class AdaptationEngine:
    """
    Harness² Recursive Adaptation Engine:
      Base Rollout -> Propose -> Probe -> Compose -> Security/Selection -> ExperienceLibrary -> Optional Promote
    """

    def __init__(
        self,
        config: SweepConfig,
        solver_model,
        improver_model,
        selector_model=None,
        memory_bridge: AdaptationMemoryBridge | None = None,
        tools=None,
        plugins=None,
        console=None,
        auto_promote: bool = False,
    ):
        self.config = config
        self.solver_model = solver_model
        self.improver_model = improver_model
        self.selector_model = selector_model or improver_model
        self.auto_promote = auto_promote

        self.tree = HarnessTree()
        self.tree.ensure_layout()
        self.ledger = RunLedger(config.run_root / "ledger.jsonl", max_rollouts_per_task=max(8, 4 * config.k + 2))
        self.memory_bridge = memory_bridge or AdaptationMemoryBridge(config)
        self.executor = RolloutExecutor(
            config, solver_model, improver_model, tools=tools, plugins=plugins, console=console
        )
        self.proposals = ProposalEngine(
            config, ModelProposer(improver_model), ModelProposer(self.selector_model), tree=self.tree
        )
        self.selection = SelectionEngine(self.proposals)
        self.library = ExperienceLibrary(config)
        self.promoter = PromotionManager(self.tree)
        self.reporter = ReportRenderer()
        config.save()

    def _run_rollout(self, task, harness_dir: Optional[Path], label: str) -> RolloutView:
        if not self.ledger.can_rollout(task.task_id):
            raise RuntimeError(f"Rollout budget exhausted for task '{task.task_id}'")
        view = self.executor.execute(task, harness_dir, label)
        status = "ok" if view.error_count == 0 else "error"
        self.ledger.record(task.task_id, "rollout", label, status, duration_ms=view.duration_ms)
        return view

    def run(self, max_tasks: int | None = None) -> list[SummaryRow]:
        tasks = self.config.benchmark.tasks()
        if max_tasks is not None:
            tasks = tasks[:max_tasks]

        base_harness = self.config.run_root / "base-harness"
        self.tree.materialise(base_harness)
        rows: list[SummaryRow] = []

        for index, task in enumerate(tasks, 1):
            print(f"[{index}/{len(tasks)}] {task.domain}: {task.task_id}")
            base = [self._run_rollout(task, None, f"base{item}") for item in range(1, self.config.k + 1)]
            all_rollouts = {item.label: item for item in base}

            def _probe(t, cand_dir: Path, lbl: str) -> RolloutView:
                rv = self._run_rollout(t, cand_dir, lbl)
                all_rollouts[lbl] = rv
                return rv

            library_context = self.library.context(task.domain)
            if self.config.mode == "parallel":
                mode_result = self.proposals.run_parallel(task, base, base_harness, library_context, probe_fn=_probe)
            else:
                mode_result = self.proposals.run_sequential(task, base, base_harness, library_context, probe_fn=_probe)

            for stage in mode_result.stages:
                self.ledger.record(
                    task.task_id,
                    "stage",
                    stage.label,
                    "fallback" if stage.fallback else "ok",
                    notes=stage.error or stage.notes,
                )

            finals = {}
            for label in mode_result.finals:
                if label in all_rollouts:
                    finals[label] = all_rollouts[label]
                else:
                    candidate_dir = self.config.run_root / "harnesses" / label
                    rollout = _probe(task, candidate_dir, label)
                    finals[label] = rollout

            chosen = self.selection.choose(task, all_rollouts, mode_result.finals)
            chosen_rollout = all_rollouts[chosen]
            chosen_dir = self.config.run_root / "harnesses" / chosen
            if not chosen_dir.is_dir():
                chosen_dir = base_harness

            notes = next((stage.notes for stage in mode_result.stages if stage.label == chosen), "")
            self.library.add(task.domain, task.task_id, chosen_dir, notes, chosen_rollout.deliverable)
            self.memory_bridge.record(task.domain, task.task_id, notes, chosen_rollout.deliverable)

            if self.auto_promote and chosen_dir != base_harness:
                promo = self.promoter.promote(chosen_dir, reason=f"auto-promote {task.task_id}", notes=notes)
                self.ledger.record(
                    task.task_id,
                    "promotion",
                    chosen,
                    "ok" if promo.get("success") else "blocked",
                    notes=str(promo.get("version") or promo.get("error") or ""),
                )

            score = self.config.benchmark.score(chosen_rollout.run_dir, task)
            rows.append(
                SummaryRow(
                    task.task_id,
                    task.domain,
                    "ok",
                    chosen,
                    score.get("score") if score else None,
                    notes,
                )
            )
        return rows
