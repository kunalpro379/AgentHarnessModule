from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

REF_PREFIX = "refs/harness/checkpoints/"


def git(root: Path, *args: str, env: dict | None = None, check: bool = True) -> str:
    e = dict(os.environ)
    e.update({"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat"})
    if env:
        e.update(env)
    res = subprocess.run(["git", *args], cwd=root, capture_output=True,
                         text=True, errors="replace", env=e, timeout=60)
    if check and res.returncode != 0:
        raise ToolError(f"git {' '.join(args)} failed: {res.stderr.strip()[:500]}")
    return res.stdout


def is_repo(root: Path) -> bool:
    return (root / ".git").exists()


def init_repo(root: Path) -> None:
    git(root, "init", "-q")


def list_checkpoints(root: Path) -> list[str]:
    try:
        out = git(root, "for-each-ref", "--format=%(refname)", REF_PREFIX)
    except ToolError:
        return []
    return sorted(r.strip() for r in out.splitlines() if r.strip())


def create_checkpoint(root: Path, label: str) -> str:
    root = Path(root)
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index"),
               "GIT_AUTHOR_NAME": "harness", "GIT_AUTHOR_EMAIL": "harness@example.com",
               "GIT_COMMITTER_NAME": "harness", "GIT_COMMITTER_EMAIL": "harness@example.com"}
        git(root, "add", "-A", env=env)
        tree = git(root, "write-tree", env=env).strip()
    head = git(root, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()
    parent = ["-p", head] if head else []
    sha = git(root, "commit-tree", tree, *parent,
              "-m", f"harness checkpoint: {label}", env=env).strip()
    n = len(list_checkpoints(root))
    git(root, "update-ref", f"{REF_PREFIX}{n:03d}", sha)
    return sha


def restore_checkpoint(root: Path, sha: str) -> list[str]:
    root = Path(root)
    git(root, "cat-file", "-e", f"{sha}^{{commit}}")
    in_checkpoint = set(git(root, "ls-tree", "-r", "--name-only", sha).splitlines())
    present = set(git(root, "ls-files", "--cached", "--others", "--exclude-standard").splitlines())
    removed = sorted(p for p in present - in_checkpoint if (root / p).exists())
    for p in removed:
        (root / p).unlink()
    git(root, "restore", f"--source={sha}", "--worktree", "--", ".")
    return removed


def git_status(ctx: ToolContext) -> str:
    """Show git status of the workspace."""
    root = Path(ctx.workspace).resolve()
    if not is_repo(root):
        raise ToolError("workspace is not a git repository")
    return git(root, "status", "--short") or "(clean)"


def git_diff(ctx: ToolContext, staged: bool = False, path: str | None = None) -> str:
    """Show the working tree diff.

    Args:
        staged: Show staged changes instead of unstaged.
        path: Optional file to limit the diff to.
    """
    root = Path(ctx.workspace).resolve()
    if not is_repo(root):
        raise ToolError("workspace is not a git repository")
    args = ["diff"]
    if staged:
        args.append("--cached")
    args += ["--", path if path else "."]
    out = git(root, *args)
    return out or "(no diff)"


def git_log(ctx: ToolContext, max_count: int = 10) -> str:
    """Show recent commit history.

    Args:
        max_count: Number of commits to show.
    """
    root = Path(ctx.workspace).resolve()
    if not is_repo(root):
        raise ToolError("workspace is not a git repository")
    return git(root, "log", f"-{int(max_count)}", "--oneline",
               "--decorate", check=False) or "(no commits)"


def checkpoint(ctx: ToolContext, label: str = "manual") -> ToolOutput:
    """Save the current working tree as a restorable checkpoint.

    Args:
        label: Short description of what this checkpoint captures.
    """
    root = Path(ctx.workspace).resolve()
    if not is_repo(root):
        raise ToolError("workspace is not a git repository")
    sha = create_checkpoint(root, label)
    return ToolOutput(f"checkpoint {sha[:10]}: {label}", kind="checkpoint",
                      data={"sha": sha, "label": label})


def revert_to_checkpoint(ctx: ToolContext, sha: str = "") -> ToolOutput:
    """Restore the working tree to a checkpoint made by checkpoint or run start.

    Args:
        sha: Checkpoint commit sha; omit to use the most recent one.
    """
    root = Path(ctx.workspace).resolve()
    if not is_repo(root):
        raise ToolError("workspace is not a git repository")
    if not sha:
        refs = list_checkpoints(root)
        if not refs:
            raise ToolError("no checkpoints exist")
        sha = git(root, "rev-parse", refs[-1]).strip()
    removed = restore_checkpoint(root, sha)
    msg = f"restored to {sha[:10]}"
    if removed:
        msg += f"; removed {len(removed)} file(s) not in checkpoint"
    return ToolOutput(msg, kind="patch", data={"sha": sha, "removed": removed})


def register_git_tools(registry) -> None:
    from Agents.HITL.Permission import Risk
    registry.register(git_status, risk=Risk.READ)
    registry.register(git_diff, risk=Risk.READ)
    registry.register(git_log, risk=Risk.READ)
    registry.register(checkpoint, risk=Risk.WORKSPACE_WRITE)
    registry.register(revert_to_checkpoint, risk=Risk.WORKSPACE_WRITE)
