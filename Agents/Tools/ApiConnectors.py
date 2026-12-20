"""Pluggable external HTTP/REST API connectors exposed to agents as callable tools."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from Agents.Tools.BaseTool import ToolOutput

_LOCK = threading.Lock()
_STORE_PATH = Path(".agents") / "api_connectors.json"


def _read() -> list[dict[str, Any]]:
    if not _STORE_PATH.exists():
        return []
    try:
        data = json.loads(_STORE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write(items: list[dict[str, Any]]) -> None:
    _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STORE_PATH.write_text(json.dumps(items, indent=2, default=str), encoding="utf-8")


def list_connectors() -> list[dict[str, Any]]:
    with _LOCK:
        return _read()


def add_connector(spec: dict[str, Any]) -> dict[str, Any]:
    name = str(spec.get("name") or "").strip()
    base_url = str(spec.get("base_url") or "").strip().rstrip("/")
    if not name or not base_url:
        raise ValueError("Both 'name' and 'base_url' are required.")
    slug = "".join(c if c.isalnum() or c == "_" else "_" for c in name.lower()).strip("_") or f"api_{uuid.uuid4().hex[:5]}"
    rec = {
        "id": slug,
        "name": name,
        "description": str(spec.get("description") or f"HTTP API connector for {name}"),
        "base_url": base_url,
        "method": str(spec.get("method") or "GET").upper(),
        "auth_header": str(spec.get("auth_header") or "Authorization"),
        "auth_prefix": str(spec.get("auth_prefix") or "Bearer "),
        "auth_env": str(spec.get("auth_env") or ""),
        "default_headers": dict(spec.get("default_headers") or {}),
        "enabled": bool(spec.get("enabled", True)),
        "scope": str(spec.get("scope") or "global"),
        "created_at": time.time(),
    }
    with _LOCK:
        items = [x for x in _read() if x.get("id") != slug]
        items.append(rec)
        _write(items)
    return rec


def delete_connector(connector_id: str) -> bool:
    with _LOCK:
        items = _read()
        kept = [x for x in items if x.get("id") != connector_id]
        if len(kept) == len(items):
            return False
        _write(kept)
        return True


def call_connector(connector_id: str, path: str = "", method: str | None = None, query: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> dict[str, Any]:
    conn = next((x for x in list_connectors() if x.get("id") == connector_id), None)
    if conn is None:
        raise KeyError(f"API connector not found: {connector_id}")
    url = conn["base_url"] + ("/" + path.lstrip("/") if path else "")
    if query:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    headers = {"Accept": "application/json", **(conn.get("default_headers") or {})}
    if conn.get("auth_env"):
        secret = os.environ.get(conn["auth_env"], "")
        if secret:
            headers[conn.get("auth_header") or "Authorization"] = f"{conn.get('auth_prefix', '')}{secret}"
    data = None
    verb = (method or conn.get("method") or "GET").upper()
    if body is not None and verb not in ("GET", "HEAD"):
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=verb)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return {"ok": True, "status": resp.status, "body": raw[:8000]}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "body": exc.read().decode("utf-8", errors="replace")[:4000]}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)}


def register_connector_tools(harness: Any) -> None:
    """Expose plugged-in HTTP/REST API connectors as callable tools on the harness."""
    from Agents.HITL.Permission import Risk

    enabled = [c for c in list_connectors() if c.get("enabled", True)]
    if not enabled:
        return

    def list_api_connectors() -> ToolOutput:
        """List all plugged-in external HTTP/REST API connectors available to call."""
        return ToolOutput(json.dumps(enabled, indent=2))

    def call_api_connector(connector_id: str, path: str = "", method: str = "", body_json: str = "") -> ToolOutput:
        """Call a plugged-in external HTTP/REST API connector.

        Args:
            connector_id: ID of the registered connector.
            path: Relative endpoint path (e.g. '/v1/items').
            method: Optional HTTP method override (GET, POST, PUT, DELETE).
            body_json: Optional JSON body string for POST/PUT requests.
        """
        parsed_body = None
        if body_json.strip():
            try:
                parsed_body = json.loads(body_json)
            except Exception as exc:
                return ToolOutput(f"Invalid body_json: {exc}", is_error=True)
        try:
            res = call_connector(connector_id, path=path, method=method or None, body=parsed_body)
            return ToolOutput(json.dumps(res, indent=2), is_error=not res.get("ok", False))
        except Exception as exc:
            return ToolOutput(str(exc), is_error=True)

    harness.tools.register(list_api_connectors, name="list_api_connectors", risk=Risk.READ)
    harness.tools.register(call_api_connector, name="call_api_connector", risk=Risk.NETWORK)
