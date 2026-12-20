from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from API.deps import _BUILT_AGENTS


def connectors_router() -> APIRouter:
    r = APIRouter(prefix="/v1/connectors", tags=["connectors"])

    @r.get("")
    async def list_api_connectors():
        from Agents.Tools.ApiConnectors import list_connectors
        return {"connectors": list_connectors()}

    @r.post("")
    async def create_api_connector(body: dict[str, Any]):
        from Agents.Tools.ApiConnectors import add_connector
        try:
            rec = add_connector(body)
            _BUILT_AGENTS.clear()
            return {"connector": rec}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @r.delete("/{connector_id}")
    async def remove_api_connector(connector_id: str):
        from Agents.Tools.ApiConnectors import delete_connector
        if not delete_connector(connector_id):
            raise HTTPException(status_code=404, detail="API connector not found.")
        _BUILT_AGENTS.clear()
        return {"deleted": connector_id}

    @r.post("/{connector_id}/test")
    async def test_api_connector(connector_id: str, body: dict[str, Any] | None = None):
        from Agents.Tools.ApiConnectors import call_connector
        payload = body or {}
        try:
            res = call_connector(
                connector_id,
                path=str(payload.get("path") or ""),
                method=payload.get("method") or None,
                query=payload.get("query") or None,
                body=payload.get("body") or None,
            )
            return res
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    return r
