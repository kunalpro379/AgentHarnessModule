"""Resource routers for the AgentVerse API."""
from API.routers.agents import agents_router
from API.routers.builder import builder_router
from API.routers.connectors import connectors_router
from API.routers.health import health_router
from API.routers.mcp import mcp_router
from API.routers.observability import observability_router
from API.routers.prompts import prompts_router
from API.routers.rag import rag_router
from API.routers.skills import skills_router
from API.routers.swarms import swarm_router
from API.routers.tools import tools_router
from API.routers.workflows import workflows_router
from API.routers.workspace import user_workspace_router

ALL_ROUTERS = [
    agents_router,
    user_workspace_router,
    builder_router,
    swarm_router,
    workflows_router,
    skills_router,
    mcp_router,
    connectors_router,
    tools_router,
    rag_router,
    observability_router,
    prompts_router,
    health_router,
]

__all__ = [
    "ALL_ROUTERS",
    "agents_router",
    "builder_router",
    "connectors_router",
    "health_router",
    "mcp_router",
    "observability_router",
    "prompts_router",
    "rag_router",
    "skills_router",
    "swarm_router",
    "tools_router",
    "user_workspace_router",
    "workflows_router",
]
