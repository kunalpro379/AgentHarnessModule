from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from typing import Any

from Agents.Types.Messages import ModelError

PROTOCOL_VERSION = "2024-11-05"


def _clean_text(text: str) -> str:
    """Drop undecodable binary mojibake some MCP servers emit as 'text'."""
    if not text:
        return ""
    if "\x00" in text:
        return "[binary content omitted]"
    bad = text.count("�")
    if bad and bad / max(len(text), 1) > 0.15:
        return "[binary content omitted]"
    return text


class McpClient:
    def __init__(self, command: list[str], name: str = "mcp", env: dict | None = None):
        self.command = command
        self.name = name
        self.env = env or {}
        self._proc: subprocess.Popen | None = None
        self._next_id = 0
        self._ready = False
        self._tools_cache: list[dict] | None = None
        self._stderr_file = None
        self._lock = threading.Lock()

    def _spawn(self) -> None:
        env = dict(os.environ)
        env.update({k: str(v) for k, v in self.env.items()})
        self._stderr_file = tempfile.TemporaryFile(mode="w+", encoding="utf-8",
                                                   errors="replace")
        self._proc = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self._stderr_file, encoding="utf-8", errors="replace",
            bufsize=1, env=env)

    def _write(self, msg: dict) -> None:
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def _connect(self) -> dict:
        with self._lock:
            return self._connect_locked()

    def _connect_locked(self) -> dict:
        if self._proc is not None and self._proc.poll() is None and self._ready:
            return {}
        self.close()
        self._spawn()
        result = self._raw_request_locked("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "harness", "version": "1.0"},
        })
        self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._ready = True
        return result

    def initialize(self) -> dict:
        return self._connect()

    def _request(self, method: str, params: dict | None = None) -> dict:
        self._connect()
        with self._lock:
            return self._raw_request_locked(method, params)

    def _raw_request(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            return self._raw_request_locked(method, params)

    def _raw_request_locked(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        msg = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)
        while True:
            line = self._proc.stdout.readline()
            if not line:
                self._ready = False
                raise ModelError(
                    f"MCP server {self.name} closed the connection"
                    + self._stderr_tail(), transient=True)
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "id" in data and "method" in data:
                self._write({"jsonrpc": "2.0", "id": data["id"],
                             "error": {"code": -32601, "message": "not supported"}})
                continue
            if data.get("id") == self._next_id:
                if "error" in data:
                    raise ModelError(f"MCP error: {data['error']}")
                return data.get("result", {})

    _send = _request

    def list_tools(self) -> list[dict]:
        if self._tools_cache is None:
            self._tools_cache = self._request("tools/list").get("tools", [])
        return self._tools_cache

    def call_tool(self, name: str, arguments: dict,
                  workspace: "Path | None" = None) -> str:
        from pathlib import Path as _P
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        workspace = _P(workspace) if workspace else None
        parts = []
        media_i = 0
        for item in result.get("content", []):
            kind = item.get("type")
            if kind == "text":
                parts.append(_clean_text(item.get("text", "")))
            elif kind in ("image", "audio", "video"):
                data = item.get("data") or ""
                mime = item.get("mimeType") or ""
                if workspace is not None:
                    from Agents.Media.Artifacts import media_label, save_media_item
                    path = save_media_item(data, mime, workspace=workspace,
                                           tool=name, kind=kind, counter=media_i)
                    media_i += 1
                    parts.append(media_label(path, mime, kind) if path
                                 else f"[{kind} content omitted]")
                else:
                    parts.append(f"[{kind} content omitted]")
            elif kind == "resource":
                res = item.get("resource") or {}
                if res.get("text"):
                    parts.append(_clean_text(res["text"]))
                elif res.get("blob"):
                    if workspace is not None:
                        from Agents.Media.Artifacts import media_label, save_media_item
                        path = save_media_item(res["blob"], res.get("mimeType") or "",
                                               workspace=workspace,
                                               tool=name, kind="resource", counter=media_i)
                        media_i += 1
                        parts.append(media_label(path, res.get("mimeType") or "", "resource")
                                     if path else "[resource omitted]")
                    else:
                        parts.append(f"[resource omitted: {res.get('uri', '?')}]")
                else:
                    parts.append(f"[resource omitted: {res.get('uri', '?')}]")
            elif kind:
                parts.append(f"[{kind} content omitted]")
        return "\n".join(p for p in parts if p) or json.dumps(result, default=str)

    def _stderr_tail(self, n: int = 400) -> str:
        if self._stderr_file is None:
            return ""
        try:
            self._stderr_file.flush()
            self._stderr_file.seek(0)
            tail = self._stderr_file.read()[-n:].strip()
            return f" | stderr: {tail}" if tail else ""
        except Exception:
            return ""

    def close(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.stdin.close()
                self._proc.terminate()
            except OSError:
                pass
        self._proc = None
        self._ready = False
        if self._stderr_file is not None:
            try:
                self._stderr_file.close()
            except OSError:
                pass
            self._stderr_file = None


MCPClient = McpClient  # alias used by older callers

