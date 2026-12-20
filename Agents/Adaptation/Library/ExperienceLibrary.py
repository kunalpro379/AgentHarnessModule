from __future__ import annotations

import json
import shutil
from pathlib import Path

from ..Config.SweepConfig import SweepConfig


class ExperienceLibrary:
    def __init__(self, config: SweepConfig):
        self.config = config

    def directory(self, domain: str) -> Path:
        safe = domain.replace("/", "__").replace("\\", "__")
        return self.config.library_root / "domains" / safe

    def add(self, domain: str, task_id: str, harness_dir: Path, notes: str,
            deliverable: str) -> Path:
        target = self.directory(domain) / "tasks" / task_id.replace("/", "__")
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        shutil.copytree(harness_dir, target / "harness", dirs_exist_ok=True)
        (target / "notes.md").write_text(notes, encoding="utf-8")
        (target / "deliverable.txt").write_text(deliverable, encoding="utf-8")
        self._rebuild_index(domain)
        return target

    def _rebuild_index(self, domain: str) -> None:
        root = self.directory(domain)
        entries = sorted((root / "tasks").glob("*")) if (root / "tasks").is_dir() else []
        lines = [f"# {domain} harness library", ""]
        for entry in entries:
            lines.append(f"- `{entry.name}`")
        (root / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def context(self, domain: str) -> Path | None:
        root = self.directory(domain)
        return root if (root / "INDEX.md").is_file() else None
