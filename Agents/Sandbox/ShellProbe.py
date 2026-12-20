from __future__ import annotations

import weakref
from typing import Literal

_Shell = Literal["sh", "powershell", "cmd"]

_shells: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()

_PROBE = 'echo "${PSEdition}"'


def detect_shell(sandbox) -> _Shell:
    """Return the command dialect a sandbox runs, probed once per instance.

    PowerShell prints its edition (Desktop/Core); sh expands the unset
    variable to an empty line; cmd falls through to the sh default.
    """
    try:
        cached = _shells.get(sandbox)
    except TypeError:
        cached = None
    if cached:
        return cached
    shell: _Shell = "sh"
    try:
        res = sandbox.run(_PROBE, timeout=30)
        if getattr(res, "exit_code", 1) == 0:
            out = (getattr(res, "stdout", "") or "").strip()
            if out in ("Desktop", "Core"):
                shell = "powershell"
    except Exception:
        pass
    try:
        _shells[sandbox] = shell
    except TypeError:
        pass
    return shell
