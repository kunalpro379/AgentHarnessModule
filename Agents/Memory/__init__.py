from .AgentMemory import AgentMemory
from .Integration import MemoryBridge, MemoryContextBuilder, MemoryHook
from .MemoryConfig import MemoryConfig
from .MemoryTools import forget, past_runs, recall, remember, register_memory_tools
from .ProjectMemory import ProjectMemory, memory_section
from .RunMemory import RunMemory

__all__ = ["AgentMemory", "MemoryBridge", "MemoryConfig", "MemoryContextBuilder",
           "MemoryEngine", "MemoryHook", "ProjectMemory", "RunMemory", "forget", "memory_section",
           "past_runs", "recall", "remember", "register_memory_tools"]


def __getattr__(name: str):
    # Lazy: the multi-user engine pulls in networkx/chromadb, which plain AgentMemory users don't need.
    if name == "MemoryEngine":
        from .Engine import MemoryEngine

        return MemoryEngine
    raise AttributeError(name)
