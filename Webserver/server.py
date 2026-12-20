"""FastAPI app factory — composition root for the HTTP server.

Route registration lives in `API.routes`; schemas in `API.schemas`.
Run: `uvicorn Webserver.server:create_app --factory`
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import FastAPI

from API.routes import ALL_ROUTERS


def create_app(container: "Container | None" = None) -> FastAPI:
    """App factory. Container is the composition root (DI).

    Mounts:
      * API routers            (/v1/agents, /v1/builder, /v1/swarms, ...)
      * platform auth+RBAC     (/platform/auth/*, /platform/org/*, /platform/owner/*)
    """
    app = FastAPI(title="AgentVerse", version="0.1.0")
    app.state.container = container or _default_container()
    try:
        from Webserver.Middleware.cors import setup_middleware
        setup_middleware(app)
    except Exception:
        pass
    for router_factory in ALL_ROUTERS:
        app.include_router(router_factory())
    try:
        from Webserver.Routes.platform_routes import create_platform_router
        app.include_router(create_platform_router())
    except Exception:
        # Platform auth needs SQL Server (AGENTSENA_MSSQL_DSN); skip if DB absent.
        pass
    return app


def _default_container() -> "Container":
    from Agents.Core.container import Container
    return Container()
