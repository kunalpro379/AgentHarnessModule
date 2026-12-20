"""Media artifact persistence for MCP/tool binary content.

Images, audio, video and resource blobs returned by MCP servers are decoded
from base64 and written under ``.agents/artifacts/`` so the agent can cite a
stable path, the CLI can preview images, and the dashboard can list/open them.
"""
from __future__ import annotations

import base64
import mimetypes
import re
import time
from pathlib import Path

from Agents.Paths import agents_dir

_MIME_EXT = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg",
    "image/gif": ".gif", "image/webp": ".webp", "image/svg+xml": ".svg",
    "image/bmp": ".bmp",
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav",
    "audio/x-wav": ".wav", "audio/ogg": ".ogg", "audio/webm": ".webm",
    "audio/mp4": ".m4a", "audio/flac": ".flac",
    "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov",
}
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def artifacts_dir(workspace: str | Path) -> Path:
    return agents_dir(workspace) / "artifacts"


def _ext_for(mime: str, kind: str) -> str:
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in _MIME_EXT:
        return _MIME_EXT[mime]
    if mime.startswith("image/"):
        return ".png"
    if mime.startswith("audio/"):
        return ".mp3"
    if mime.startswith("video/"):
        return ".mp4"
    guess = mimetypes.guess_extension(mime) if mime else None
    return guess or f".{kind or 'bin'}"


def save_media_item(data: str, mime: str, *, workspace: str | Path,
                    tool: str = "media", kind: str = "file",
                    counter: int = 0) -> Path | None:
    """Decode base64 media and persist it under .agents/artifacts/.

    Returns the written path, or None when data is missing/undecodable.
    """
    if not data:
        return None
    try:
        raw = base64.b64decode(data, validate=False)
    except Exception:
        return None
    if not raw:
        return None
    out_dir = artifacts_dir(workspace)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_tool = _SAFE.sub("_", tool)[:40] or "media"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}_{safe_tool}_{counter}{_ext_for(mime, kind)}"
    path = out_dir / name
    path.write_bytes(raw)
    return path


def media_label(path: Path, mime: str, kind: str) -> str:
    size_kb = path.stat().st_size / 1024
    return (f"[{kind} saved: {path} ({mime or 'application/octet-stream'}, "
            f"{size_kb:.1f} KB) - open it to view]")
