

from .GoalPlugin import GoalPlugin
from .Plugin import Plugin, PluginRegistry
from .SteeringPlugin import SteeringPlugin
from .TodosPlugin import TodosPlugin

__all__ = ["Plugin", "PluginRegistry", "TodosPlugin", "GoalPlugin",
           "SteeringPlugin", "builtin_plugins"]


def builtin_plugins() -> PluginRegistry:
    registry = PluginRegistry()
    registry.register(TodosPlugin())
    registry.register(GoalPlugin())
    registry.register(SteeringPlugin())
    return registry
