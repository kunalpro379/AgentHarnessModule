"""
HarnessTree — 8-Component Editable Agent Harness Manager for HarnessAgents/.agents/
Manages:
  1. prompts/SystemInstructions.md
  2. prompts/Guardrails.md
  3. prompts/ToolGuidance.md
  4. skills/<name>/SKILL.md
  5. scripts/<name>.py
  6. subagents/roster.json
  7. plugins/
  8. .harness/memory/ + adaptation library lessons
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from Agents.Paths import agents_dir

_SAFE_REL = re.compile(r"^(prompts|skills|scripts|subagents)/[A-Za-z0-9_./-]+\.(md|py|json)$")


def default_harness_root() -> Path:
    return Path(__file__).resolve().parents[2]


class HarnessTree:
    """Reads, materialises, snapshots, and injects the .agents/ harness surface."""

    def __init__(self, harness_root: Optional[Path] = None):
        self.harness_root = Path(harness_root or default_harness_root()).resolve()
        self.agents_dir = agents_dir(self.harness_root)
        self.prompts_dir = self.agents_dir / "prompts"
        self.skills_dir = self.agents_dir / "skills"
        self.scripts_dir = self.agents_dir / "scripts"
        self.subagents_dir = self.agents_dir / "subagents"
        self.versions_dir = self.agents_dir / ".harness" / "versions"
        app = self.harness_root if (self.harness_root / "Prompts").is_dir() else self.harness_root / "Application"
        self.default_prompts_dir = app / "Prompts"

    def ensure_layout(self) -> None:
        for d in (self.prompts_dir, self.skills_dir, self.scripts_dir, self.subagents_dir, self.versions_dir):
            d.mkdir(parents=True, exist_ok=True)
        sys_prompt = self.prompts_dir / "SystemInstructions.md"
        base_sys = self.default_prompts_dir / "SystemInstructions.md"
        if not sys_prompt.exists() and base_sys.is_file():
            sys_prompt.write_text(base_sys.read_text(encoding="utf-8"), encoding="utf-8")

    @staticmethod
    def is_safe_rel_path(rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/").lstrip("/")
        if ".." in norm.split("/"):
            return False
        return bool(_SAFE_REL.fullmatch(norm))

    def collect_editable_files(self, source_dir: Optional[Path] = None) -> Dict[str, str]:
        """Collects editable harness files keyed by relative path (e.g. prompts/Guardrails.md)."""
        root = Path(source_dir) if source_dir else self.agents_dir
        files: Dict[str, str] = {}

        for folder, pattern in (
            ("prompts", "*.md"),
            ("scripts", "*.py"),
            ("subagents", "*.json"),
        ):
            sub = root / folder
            if sub.is_dir():
                for p in sorted(sub.glob(pattern)):
                    if p.is_file():
                        files[f"{folder}/{p.name}"] = p.read_text(encoding="utf-8", errors="replace")

        skills = root / "skills"
        if skills.is_dir():
            for p in sorted(skills.rglob("SKILL.md")):
                rel_parts = p.relative_to(skills).parts
                if any(part.startswith(".") or part == "node_modules" for part in rel_parts):
                    continue
                rel = f"skills/{p.relative_to(skills).as_posix()}"
                files[rel] = p.read_text(encoding="utf-8", errors="replace")

        # Ensure SystemInstructions.md is always present as a baseline
        if "prompts/SystemInstructions.md" not in files:
            base_sys = self.default_prompts_dir / "SystemInstructions.md"
            if base_sys.is_file():
                files["prompts/SystemInstructions.md"] = base_sys.read_text(encoding="utf-8", errors="replace")

        return files

    def materialise(self, destination: Path) -> Path:
        """Copies current .agents/ editable tree into an isolated candidate directory."""
        self.ensure_layout()
        dest = Path(destination)
        dest.mkdir(parents=True, exist_ok=True)
        for rel, content in self.collect_editable_files().items():
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return dest

    def load_roster(self, default_roster: Dict[str, Any]) -> Dict[str, Any]:
        roster_file = self.subagents_dir / "roster.json"
        if roster_file.is_file():
            try:
                data = json.loads(roster_file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data:
                    return data
            except Exception:
                pass
        return dict(default_roster)

    def load_instructions(self, candidate_dir: Optional[Path] = None, profile: Optional[str] = None) -> str:
        """Loads SystemInstructions + Guardrails + ToolGuidance + script catalog.

        A use-case profile (e.g. ``profile="finance"``) with its own ``prompts/<profile>/`` folder
        loads that folder instead: ``*System.md`` first, ``*Guardrails.md`` second, the rest
        alphabetically, then the generic ToolGuidance.
        """
        root = Path(candidate_dir) if candidate_dir else self.agents_dir
        prof_dir = root / "prompts" / profile if profile and profile != "default" else None
        if prof_dir is not None and prof_dir.is_dir():
            def rank(p: Path) -> tuple:
                return (0 if p.stem.endswith("System") else 1 if p.stem.endswith("Guardrails") else 2, p.name)

            files = sorted(prof_dir.glob("*.md"), key=rank)
            if files:
                tool_guidance = root / "prompts" / "ToolGuidance.md"
                if tool_guidance.is_file():
                    files.append(tool_guidance)
                texts = [p.read_text(encoding="utf-8", errors="replace").strip() for p in files]
                return "\n\n".join(t for t in texts if t)
        parts: list[str] = []

        sys_p = root / "prompts" / "SystemInstructions.md"
        if not sys_p.is_file():
            sys_p = root / "SystemInstructions.md"
        if not sys_p.is_file():
            sys_p = self.default_prompts_dir / "SystemInstructions.md"
        if sys_p.is_file():
            parts.append(sys_p.read_text(encoding="utf-8", errors="replace").strip())

        for extra_name in ("Guardrails.md", "ToolGuidance.md"):
            ep = root / "prompts" / extra_name
            if not ep.is_file():
                ep = root / extra_name
            if ep.is_file():
                txt = ep.read_text(encoding="utf-8", errors="replace").strip()
                if txt:
                    parts.append(txt)

        scripts_dir = root / "scripts"
        if scripts_dir.is_dir():
            py_files = sorted(p.name for p in scripts_dir.glob("*.py") if p.is_file())
            if py_files:
                parts.append(
                    "Deterministic Scripts (.agents/scripts):\n"
                    + "\n".join(f"- {scripts_dir / name}" for name in py_files)
                )

        return "\n\n".join(p for p in parts if p)

    def active_version(self) -> str:
        meta = self.agents_dir / ".harness" / "active_version.json"
        if meta.is_file():
            try:
                return json.loads(meta.read_text(encoding="utf-8")).get("version", "v0")
            except Exception:
                pass
        return "v0"

    def list_versions(self) -> list[Dict[str, Any]]:
        if not self.versions_dir.is_dir():
            return []
        versions = []
        for d in sorted(self.versions_dir.iterdir()):
            if not d.is_dir():
                continue
            meta_file = d / "metadata.json"
            meta = {}
            if meta_file.is_file():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    pass
            versions.append({"version": d.name, **meta})
        return versions
