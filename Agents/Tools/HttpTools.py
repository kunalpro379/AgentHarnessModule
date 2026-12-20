from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

_MAX_BODY = 200_000
_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")


def _risk_for(args: dict) -> Risk:
    return Risk.READ if str(args.get("method", "GET")).upper() in ("GET", "HEAD") \
        else Risk.EXTERNAL


def http_request(ctx: ToolContext, method: str, url: str,
                 headers: dict[str, str] | None = None,
                 body: str | None = None,
                 timeout: int = 30) -> ToolOutput:
    """Make an HTTP request to any URL with custom method, headers and body.

    Args:
        method: HTTP method (GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS).
        url: Full http:// or https:// URL.
        headers: Optional request headers dict.
        body: Optional request body (string; JSON-encoded dicts are sent as-is).
        timeout: Timeout in seconds (default 30, max 120).
    """
    m = (method or "GET").upper().strip()
    if m not in _METHODS:
        raise ToolError(f"unsupported method {m!r}; expected one of {_METHODS}")
    target = (url or "").strip()
    if not (target.startswith("http://") or target.startswith("https://")):
        raise ToolError("url must start with http:// or https://")
    secs = max(1, min(int(timeout or 30), 120))

    data = None
    if body is not None:
        data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode()
    hdrs = {"User-Agent": "HarnessAgents/1.0", "Accept": "*/*"}
    if headers:
        hdrs.update({str(k): str(v) for k, v in headers.items()})
    if data is not None and "Content-Type" not in hdrs and "content-type" not in {k.lower() for k in hdrs}:
        hdrs["Content-Type"] = "application/json" if isinstance(body, (dict, list)) else "text/plain"

    req = urllib.request.Request(target, data=data, headers=hdrs, method=m)
    try:
        with urllib.request.urlopen(req, timeout=secs) as resp:
            status = resp.status
            resp_headers = dict(resp.headers.items())
            raw = resp.read(_MAX_BODY + 1)
            final_url = resp.geturl()
    except urllib.error.HTTPError as exc:
        status = exc.code
        resp_headers = dict(exc.headers.items()) if exc.headers else {}
        try:
            raw = exc.read(_MAX_BODY + 1)
        except Exception:
            raw = b""
        final_url = target
    except Exception as exc:
        raise ToolError(f"request failed: {exc}") from None

    truncated = len(raw) > _MAX_BODY
    text = raw[:_MAX_BODY].decode("utf-8", errors="replace")
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except Exception:
            pass

    lines = [f"{m} {final_url} -> {status}"]
    interesting = {k: v for k, v in resp_headers.items()
                   if k.lower() in ("content-type", "content-length", "location",
                                    "server", "date", "set-cookie")}
    if interesting:
        lines.append("headers: " + json.dumps(interesting, ensure_ascii=False))
    lines.append("--- body ---")
    lines.append(text if text else "(empty body)")
    if truncated:
        lines.append(f"[truncated at {_MAX_BODY} bytes]")
    return ToolOutput("\n".join(lines), is_error=status >= 400,
                      kind="http",
                      data={"status": status, "method": m, "url": final_url})


def register_http_tools(registry) -> None:
    registry.register(http_request, name="http_request", risk=_risk_for)
