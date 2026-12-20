from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class RolloutView:
    label: str
    run_id: str
    run_dir: Path
    instruction: str
    trajectory: str
    deliverable: str
    error_count: int = 0
    duration_ms: float = 0.0


class EvidenceBuilder:
    """Builds isolated evidence workspaces preserving full nested .agents/ harness trees."""

    def __init__(self, root: Path):
        self.root = Path(root)

    @staticmethod
    def _copy_harness_tree(src: Path, dst: Path) -> None:
        dst.mkdir(parents=True, exist_ok=True)
        src_path = Path(src)
        if not src_path.is_dir():
            return
        for item in src_path.rglob("*"):
            if item.is_file() and (item.suffix in (".md", ".py", ".json")):
                rel = item.relative_to(src_path)
                if ".harness" in rel.parts or "__pycache__" in rel.parts:
                    continue
                target = dst / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)

    def build_task(
        self,
        task_id: str,
        instruction: str,
        rollouts: list[RolloutView],
        harness_dir: Path,
        library_dir: Optional[Path] = None,
        pool: Optional[list[tuple[str, Path, Optional[RolloutView]]]] = None,
        decisions: Optional[dict[str, str]] = None,
    ) -> Path:
        root = self.root / task_id.replace("/", "__")
        if root.exists():
            shutil.rmtree(root)
        (root / "rollouts").mkdir(parents=True)
        (root / "deliverables").mkdir()
        (root / "task.md").write_text(instruction, encoding="utf-8")
        self._copy_harness_tree(harness_dir, root / "harness")

        for rollout in rollouts:
            (root / "rollouts" / f"{rollout.label}.md").write_text(rollout.trajectory, encoding="utf-8")
            (root / "deliverables" / f"{rollout.label}.md").write_text(rollout.deliverable, encoding="utf-8")

        if library_dir and Path(library_dir).is_dir():
            shutil.copytree(library_dir, root / "library", dirs_exist_ok=True)

        if pool:
            (root / "pool").mkdir(exist_ok=True)
            for label, candidate_dir, rollout in pool:
                target = root / "pool" / label
                target.mkdir(parents=True)
                self._copy_harness_tree(candidate_dir, target / "harness")
                if rollout:
                    (target / "rollout.md").write_text(rollout.trajectory, encoding="utf-8")
                    (target / "deliverable.md").write_text(rollout.deliverable, encoding="utf-8")

        for label, notes in (decisions or {}).items():
            (root / "decisions").mkdir(exist_ok=True)
            (root / "decisions" / f"{label}.md").write_text(notes or "No decision notes.", encoding="utf-8")

        return root
