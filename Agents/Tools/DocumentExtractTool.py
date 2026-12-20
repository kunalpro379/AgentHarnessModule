"""General local document extraction tool powered by MarkerExtractor / pypdf (no external API keys)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry


def extract_document_fields(
    ctx: ToolContext,
    document_path: str,
    extraction_prompt: str = "",
    max_chars: int = 16000,
) -> ToolOutput:
    """Extract text, Markdown pages, and structured tables from a local PDF/image/text document using local Marker.

    Args:
        document_path: Path to the local document file.
        extraction_prompt: Optional instructions describing which fields to focus on.
        max_chars: Maximum markdown characters to return.
    """
    from Agents.DataEngine.Extraction import default_registry
    p = Path(document_path)
    if not p.is_absolute() and ctx is not None and getattr(ctx, "workspace", None):
        p = Path(ctx.workspace) / p
    p = p.resolve()
    if not p.exists() or not p.is_file():
        return ToolOutput(f"Document not found: {p}", is_error=True)

    blob = p.read_bytes()
    suffix = p.suffix.lower() or ".pdf"
    try:
        res = default_registry().extract(blob, suffix, p.name)
    except (ValueError, KeyError) as exc:
        return ToolOutput(str(exc), is_error=True)
    payload = {
        "filename": p.name,
        "service": res.service,
        "engine": res.engine,
        "kind": res.kind,
        "confidence": res.confidence,
        "warnings": res.warnings,
        "page_count": res.page_count,
        "extraction_prompt": extraction_prompt,
        "tables_count": len(res.tables),
        "tables": [t.raw for t in res.tables],
        "markdown": (res.markdown or "")[:max_chars],
    }
    return ToolOutput(json.dumps(payload, ensure_ascii=False, default=str), data=payload)


def register_document_extract_tools(registry: ToolRegistry) -> None:
    registry.register(extract_document_fields, risk=Risk.READ)
