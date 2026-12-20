from __future__ import annotations

from pathlib import Path
from typing import Callable

from Agents.Sandbox.Process import ExecResult
from .Hook import Hook


class PostEditHook(Hook):
    name = "post-edit"
    events = {"Patch"}

    def __init__(self, run_check: Callable | None = None):
        self._run_check = run_check

    def handle(self, event) -> str:
        data = event.data if hasattr(event, "data") else {}
        path = data.get("path", "")
        if not str(path).endswith(".py") or self._run_check is None:
            return ""
        res: ExecResult = self._run_check()
        if res.exit_code in (0, 5) or res.timed_out:
            return ""
        tail = (res.stdout or res.stderr or "")[-3000:]
        return f"[hook] verification failed after edit:\n{tail}"
