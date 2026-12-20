"""Where everything lives. One tree, ``<repo>/.agents`` (outside Application/):

    .agents/
      prompts/ skills/ subagents/ config/ plugins/   what the agent IS (edited by people and by adaptation)
      mcps/mcps.json                                  MCP servers
      scripts/                                        scripts the agent wrote and ran, kept for reuse
      sessions/                                       conversations: users/<id>/ memory docs, threads, events, contexts
      memory/                                         vector + graph memory stores (chroma_memory, cognee)
      knowledge/                                      uploaded documents and what is derived from them
                                                      (vault, chroma, staging, data_engine, datasets, assets, *.db)
      storage/                                        application data: databases, exports, call audits, secrets
      .harness/                                       per-user adaptation: preferences, learnings, voice fine-tuning,
                                                      adaptation runs/library, versions, usage, backups

A workspace other than the repo/Application (tests, sandboxed sub-agents) keeps its own ``<ws>/.agents``.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

_APP_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _APP_ROOT.parent
AGENTS_ROOT = Path(os.environ.get("AGENTS_DIR") or (_REPO_ROOT / ".agents")).resolve()

LAYOUT = ("prompts", "skills", "subagents", "config", "plugins", "mcps", "scripts", "sessions", "memory",
          "knowledge", "storage", ".harness")


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def _is_app_root(ws: Path) -> bool:
    """True for this repo's Application/ folder, however it was spelled or imported (drive-letter case, a second
    import root on sys.path). Such a workspace must never get its own Application/.agents tree."""
    return _same(ws, _APP_ROOT) or (ws.name.lower() == "application" and _same(ws.parent, _REPO_ROOT))


def canonical_workspace(workspace: str | Path | None = None) -> Path:
    """The application root (Application/) for None or the repo root; any other path is returned as is."""
    if workspace is None:
        return _APP_ROOT
    ws = Path(workspace).resolve()
    if _same(ws, _REPO_ROOT) or _is_app_root(ws):
        return _APP_ROOT
    return ws


def agents_dir(workspace: str | Path | None = None) -> Path:
    ws = canonical_workspace(workspace)
    if ws.name == ".agents":
        return ws
    if _is_app_root(ws):
        return AGENTS_ROOT
    return ws / ".agents"


def state_dir(workspace: str | Path | None = None) -> Path:
    """.agents/.harness: per-user adaptation (preferences, learnings, fine-tuning, usage, adaptation runs)."""
    return agents_dir(workspace) / ".harness"


def storage_dir(workspace: str | Path | None = None) -> Path:
    """.agents/storage: databases, exports, call audits, secrets."""
    return agents_dir(workspace) / "storage"


def knowledge_dir(workspace: str | Path | None = None) -> Path:
    """.agents/knowledge: uploaded documents and everything derived from them."""
    return agents_dir(workspace) / "knowledge"


def memory_dir(workspace: str | Path | None = None) -> Path:
    """.agents/memory: vector and graph memory stores."""
    return agents_dir(workspace) / "memory"


def mcps_file(workspace: str | Path | None = None) -> Path:
    return agents_dir(workspace) / "mcps" / "mcps.json"


def scripts_dir(workspace: str | Path | None = None) -> Path:
    return agents_dir(workspace) / "scripts"


def resolve_path(rel_or_abs: str | Path, workspace: str | Path | None = None) -> Path:
    """Absolute paths pass through; ``.agents/...`` resolves into the agents tree; others against the workspace."""
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p
    ws = canonical_workspace(workspace)
    parts = p.parts
    if parts and parts[0] == ".agents":
        return agents_dir(ws).joinpath(*parts[1:]).resolve()
    return (ws / p).resolve()


def ensure_layout(workspace: str | Path | None = None) -> Path:
    root = agents_dir(workspace)
    for name in LAYOUT:
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def sessions_dir(workspace: str | Path | None = None, *, migrate: bool = True) -> Path:
    """.agents/sessions: users/<id>/, events/, contexts/ (auto-migrating a legacy ``.sessions``)."""
    ws = canonical_workspace(workspace)
    target = agents_dir(ws) / "sessions"
    if migrate:
        target.mkdir(parents=True, exist_ok=True)
        legacy = ws / ".sessions"
        if legacy.is_dir() and legacy != target:
            for item in list(legacy.iterdir()):
                dest = target / item.name
                try:
                    if not dest.exists():
                        shutil.move(str(item), str(dest))
                    elif item.is_dir() and dest.is_dir():
                        shutil.copytree(item, dest, dirs_exist_ok=True)
                        shutil.rmtree(item, ignore_errors=True)
                except Exception:
                    pass
            try:
                if not any(legacy.iterdir()):
                    legacy.rmdir()
            except Exception:
                pass
    return target


def skills_dir(workspace: str | Path | None = None) -> Path:
    return agents_dir(workspace) / "skills"


def plugins_dir(workspace: str | Path | None = None) -> Path:
    return agents_dir(workspace) / "plugins"
