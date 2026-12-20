from __future__ import annotations

from typing import TYPE_CHECKING, Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

if TYPE_CHECKING:
    from Agents.facade import AgentVerse

from API.deps import _av


def health_router() -> APIRouter:
    r = APIRouter(tags=["health"])

    @r.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}
    return r


