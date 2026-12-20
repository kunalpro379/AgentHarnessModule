"""AutomationBuilder: NL -> WorkflowSpec -> Graph-run automations.

Existing browser selector/step planners remain exported unchanged.
"""
from .selector_resolver import resolve_selector_with_harness, plan_exploration_step_with_harness
from .workflow_spec import WorkflowSpec, NodeSpec, EdgeSpec
from .planner import plan_workflow, plan_workflow_safe, fallback_workflow
from .store import save as save_workflow, load as load_workflow
from .store import list_all as list_workflows, delete as delete_workflow
from .store import touch_state, get_state
from .functions import FUNCTION_REGISTRY, register_function, resolve as resolve_function
from .executor import compile_graph
from .runner import AutomationRunner, AutomationResult
from .scheduler import AutomationScheduler
from .builder import AutomationBuilder

__all__ = [
    "AutomationBuilder",
    "AutomationResult",
    "AutomationRunner",
    "AutomationScheduler",
    "EdgeSpec",
    "FUNCTION_REGISTRY",
    "NodeSpec",
    "WorkflowSpec",
    "compile_graph",
    "delete_workflow",
    "fallback_workflow",
    "get_state",
    "list_workflows",
    "load_workflow",
    "plan_exploration_step_with_harness",
    "plan_workflow",
    "plan_workflow_safe",
    "register_function",
    "resolve_function",
    "resolve_selector_with_harness",
    "save_workflow",
    "touch_state",
]
