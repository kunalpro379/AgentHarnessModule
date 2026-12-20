"""PromotionManager — Versioned snapshots, safe promotion to .agents/, and instant rollback."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Optional

from Agents.ContextMgmt.HarnessTree import HarnessTree
from ..Security.StaticSecurityGate import StaticSecurityGate


class PromotionManager:
    """Promotes validated Harness² candidate trees into live HarnessAgents/.agents/ with rollback."""

    def __init__(self, tree: Optional[HarnessTree] = None):
        self.tree = tree or HarnessTree()
        self.tree.ensure_layout()

    def _next_version_name(self) -> str:
        existing = self.tree.list_versions()
        nums = []
        for item in existing:
            v = str(item.get("version", ""))
            if v.startswith("v") and v[1:].isdigit():
                nums.append(int(v[1:]))
        next_num = (max(nums) + 1) if nums else 1
        return f"v{next_num}"

    def snapshot_current(self, reason: str = "pre-promote") -> str:
        """Creates an immutable snapshot of the current live .agents/ harness."""
        version = self._next_version_name()
        snap_dir = self.tree.versions_dir / version
        snap_dir.mkdir(parents=True, exist_ok=True)
        for rel, content in self.tree.collect_editable_files().items():
            target = snap_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        (snap_dir / "metadata.json").write_text(
            json.dumps({"version": version, "reason": reason, "timestamp": time.time()}, indent=2),
            encoding="utf-8",
        )
        return version

    def promote(self, candidate_dir: Path, reason: str = "", notes: str = "") -> Dict[str, Any]:
        """Validates candidate_dir through StaticSecurityGate, snapshots current, and promotes to .agents/."""
        cand_path = Path(candidate_dir)
        if not cand_path.is_dir():
            return {"success": False, "error": f"Candidate directory not found: {cand_path}"}

        files = self.tree.collect_editable_files(cand_path)
        issues = StaticSecurityGate.scan_tree(files)
        if issues:
            return {"success": False, "error": "Security gate blocked promotion", "issues": issues}

        backup_ver = self.snapshot_current(reason=f"backup before promoting {cand_path.name}")

        promoted_files: list[str] = []
        for rel, content in files.items():
            if not HarnessTree.is_safe_rel_path(rel):
                continue
            dest = self.tree.agents_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            promoted_files.append(rel)

        new_ver = self.snapshot_current(reason=reason or f"promoted from {cand_path.name}")
        meta_path = self.tree.agents_dir / ".harness" / "active_version.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps({
                "version": new_ver,
                "previous_version": backup_ver,
                "promoted_from": str(cand_path),
                "notes": notes[:1000],
                "files": promoted_files,
                "timestamp": time.time(),
            }, indent=2),
            encoding="utf-8",
        )
        return {
            "success": True,
            "version": new_ver,
            "previous_version": backup_ver,
            "promoted_files": promoted_files,
        }

    def rollback(self, target_version: Optional[str] = None) -> Dict[str, Any]:
        """Reverts live .agents/ editable components to a prior immutable snapshot."""
        versions = self.tree.list_versions()
        if not versions:
            return {"success": False, "error": "No version snapshots available to rollback."}

        if not target_version:
            active = self.tree.active_version()
            meta_file = self.tree.agents_dir / ".harness" / "active_version.json"
            if meta_file.is_file():
                try:
                    target_version = json.loads(meta_file.read_text(encoding="utf-8")).get("previous_version")
                except Exception:
                    pass
            if not target_version:
                candidates = [v["version"] for v in versions if v["version"] != active]
                target_version = candidates[-1] if candidates else versions[-1]["version"]

        snap_dir = self.tree.versions_dir / target_version
        if not snap_dir.is_dir():
            return {"success": False, "error": f"Snapshot '{target_version}' not found."}

        restored: list[str] = []
        for rel, content in self.tree.collect_editable_files(snap_dir).items():
            dest = self.tree.agents_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            restored.append(rel)

        meta_path = self.tree.agents_dir / ".harness" / "active_version.json"
        meta_path.write_text(
            json.dumps({"version": target_version, "rolled_back_at": time.time(), "files": restored}, indent=2),
            encoding="utf-8",
        )
        return {"success": True, "version": target_version, "restored_files": restored}
