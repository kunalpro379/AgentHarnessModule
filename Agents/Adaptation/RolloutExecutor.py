from __future__ import annotations

import json
import time
from pathlib import Path

from Agents.Agents.AgentConfig import AgentConfig
from Agents.Agents.Harness import Harness
from Agents.Benchmarks.BenchmarkAdapter import BenchmarkTask
from Agents.ContextMgmt.HarnessTree import HarnessTree
from Agents.LLM.Model import ModelProvider
from Agents.Skills import SkillHub
from Agents.Storage.EventLog import EventLog

from .Config.SweepConfig import SweepConfig
from .Evidence.EvidenceBuilder import RolloutView


class RolloutExecutor:
    """Executes isolated candidate harness rollouts applying full .agents/ components."""

    def __init__(
        self,
        config: SweepConfig,
        model: ModelProvider,
        improver_model: ModelProvider,
        tools=None,
        plugins=None,
        console=None,
        verbose: bool = True,
    ):
        self.config = config
        self.model = model
        self.improver_model = improver_model
        self.tools = tools
        self.plugins = plugins
        self.console = console
        self.verbose = verbose
        self.tree = HarnessTree()

    def execute(self, task: BenchmarkTask, harness_dir: Path | None, label: str) -> RolloutView:
        started = time.time()
        run_id = f"{self.config.namespace}/{task.task_id}/{label}"
        run_dir = self.config.run_root / "executions" / task.task_id.replace("/", "__") / label
        run_dir.mkdir(parents=True, exist_ok=True)
        log_path = run_dir / "events.jsonl"
        log = EventLog(log_path)
        config = AgentConfig(**self.config.agent_config.__dict__)
        kwargs = {}
        if self.tools is not None:
            kwargs["tools"] = self.tools
        harness = Harness(
            model=self.model,
            workspace=self.config.workspace,
            config=config,
            log=log,
            **kwargs,
        )
        if self.plugins is not None:
            self.plugins.install(harness)
        self._apply_candidate(harness, harness_dir)
        if self.verbose and self.console is not None:
            self.console.dim(f"  ▸ rollout {label} — {task.task_id}")
            from Agents.Cli.Console import event_printer
            log.subscribe(event_printer(self.console))
        result = harness.run(task.instruction)
        trajectory, error_count = self._trajectory(log_path, result.text)
        (run_dir / "trajectory.md").write_text(trajectory, encoding="utf-8")
        (run_dir / "result.txt").write_text(result.text, encoding="utf-8")
        deliverable = self.config.benchmark.deliverable(run_dir)
        (run_dir / "deliverable.txt").write_text(deliverable, encoding="utf-8")
        duration_ms = (time.time() - started) * 1000.0
        return RolloutView(
            label=label,
            run_id=run_id,
            run_dir=run_dir,
            instruction=task.instruction,
            trajectory=trajectory,
            deliverable=deliverable,
            error_count=error_count,
            duration_ms=duration_ms,
        )

    def _apply_candidate(self, harness: Harness, harness_dir: Path | None) -> None:
        """Applies all 8 candidate harness components (prompts, guardrails, guidance, skills, scripts, roster)."""
        if harness_dir is None:
            return
        cand_dir = Path(harness_dir)
        instructions = self.tree.load_instructions(cand_dir)
        if instructions:
            harness.builder.instructions = instructions

        cand_skills = cand_dir / "skills"
        if cand_skills.is_dir():
            # Inject candidate skills into the skills context section ahead of live skills
            hub = SkillHub(target_skills_dir=cand_skills, extra_roots=[self.tree.skills_dir])
            cand_list = hub.registry.list()
            if cand_list:
                harness.builder.sections["candidate_skills"] = lambda _s: (
                    "Candidate Skills:\n"
                    + "\n".join(f"- {sk.name} — {sk.description}" for sk in cand_list)
                )

        roster_path = cand_dir / "subagents" / "roster.json"
        if roster_path.is_file():
            try:
                harness.config.agent_roster = json.loads(roster_path.read_text(encoding="utf-8"))
            except Exception:
                pass

    def _trajectory(self, path: Path, final_text: str) -> tuple[str, int]:
        lines = [f"[FINAL] {final_text}"]
        errors = 0
        if path.is_file():
            for raw in path.read_text(encoding="utf-8").splitlines():
                if not raw.strip():
                    continue
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                data = event.get("data", {})
                if event.get("type") == "ToolCall":
                    lines.append(f"[ACTION] {data.get('name')} {data.get('arguments')}")
                elif event.get("type") == "ToolResult":
                    lines.append(f"[OBSERVATION] {data.get('content', '')}")
                elif event.get("type") == "Error":
                    errors += 1
                    lines.append(f"[ERROR] {data.get('message', '')}")
        return "\n".join(lines), errors
