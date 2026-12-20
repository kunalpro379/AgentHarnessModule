"""Auto-discovery loader for workflows under `Workflows.Flows.<Name>`.

Convention: each flow folder has `workflow.py` exposing `WORKFLOW_SPEC`
(a `WorkflowSpec`). `load_flows()` imports every flow module and
registers its spec — call once at boot.

    from Workflows.Registry.loader import load_flows
    registry = WorkflowRegistry()
    load_flows(registry)          # discovers Flows/*/workflow.py
"""
from __future__ import annotations

import importlib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from Workflows.Registry.workflow_registry import WorkflowRegistry


def _flow_dirs(flows_pkg: str = "Workflows.Flows") -> list[str]:
    """Names of flow folders (dirs with workflow.py), sorted."""
    pkg = importlib.import_module(flows_pkg)
    pkg_dir = Path(pkg.__file__).parent
    return sorted(
        d.name for d in pkg_dir.iterdir()
        if d.is_dir()
        and not d.name.startswith(("_", "."))
        and (d / "workflow.py").exists()
    )


def load_flows(
    registry: "WorkflowRegistry",
    flows_pkg: str = "Workflows.Flows",
) -> int:
    """Import every `Flows/<Name>/workflow.py` and register WORKFLOW_SPEC.

    Returns the number of flows registered. Missing/invalid specs are
    skipped silently — a broken flow must not take down boot.
    """
    count = 0
    for name in _flow_dirs(flows_pkg):
        try:
            module = importlib.import_module(f"{flows_pkg}.{name}.workflow")
            spec = getattr(module, "WORKFLOW_SPEC", None)
            if spec is not None:
                registry.register(spec)
                count += 1
        except Exception:
            continue
    return count
