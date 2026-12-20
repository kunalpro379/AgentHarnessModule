from __future__ import annotations

import os
import platform
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

_AGENTS_MD_CAP = 16000
_DISCOVERY_DEPTH = 2
_SKIP_DIRS = {"node_modules", "dist", "build", "target", "__pycache__",
              "venv", ".venv", "site-packages", "vendor", ".git"}
_DISCOVERED = ("AGENTS.md", "README.md")


def _probe_platform() -> str:
    return platform.system() or "unknown"


def _git_branch(root: Path) -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                             cwd=root, capture_output=True, text=True, errors="replace", timeout=5)
        return out.stdout.strip()
    except Exception:
        return ""


def _read_agents_md(root: Path) -> str:
    p = root / "AGENTS.md"
    if not p.is_file():
        return ""
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if len(text) > _AGENTS_MD_CAP:
        text = text[:_AGENTS_MD_CAP] + "\n[... truncated; read AGENTS.md for the rest]"
    return text


def _discover_docs(root: Path, depth: int = _DISCOVERY_DEPTH) -> list[str]:
    links: list[str] = []
    base = root.resolve()

    def visit(d: Path, level: int) -> None:
        if level > depth or len(links) >= 15:
            return
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for e in entries:
            if e.is_dir():
                if e.name in _SKIP_DIRS or e.name.startswith("."):
                    continue
                visit(e, level + 1)
            elif e.name in _DISCOVERED and e.parent != base:
                try:
                    links.append(str(e.relative_to(base)).replace("\\", "/"))
                except ValueError:
                    pass

    visit(base, 1)
    return links


def environment_section(state: Any) -> str:
    root = Path(getattr(state, "workspace", ".")).resolve()
    lines = [
        f"Platform: {_probe_platform()} {platform.release()} ({platform.machine()})",
        f"Date: {date.today().isoformat()}",
        f"Working directory: {root}",
    ]
    branch = _git_branch(root)
    if branch:
        lines.append(f"Git branch: {branch}")
    agents = _read_agents_md(root)
    if agents:
        lines.append("AGENTS.md:\n" + agents)
    links = _discover_docs(root)
    if links:
        lines.append("Nearby docs (read on demand): " + ", ".join(links))
    return "\n".join(lines)
