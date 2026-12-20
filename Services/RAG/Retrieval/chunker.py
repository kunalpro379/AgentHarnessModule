"""Chunking strategies — Strategy pattern.

  recursive — split on separators hierarchy (langchain-style)
  fixed      — fixed-size chunks with overlap
  semantic   — split on embedding-similarity dips (needs embedder)
  markdown   — header-aware splitting for docs
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Chunk:
    text: str
    index: int
    metadata: dict[str, Any] = field(default_factory=dict)
    token_count: int | None = None


class Chunker:
    """Base/protocol for all chunkers. Subclass or register via factory."""

    name: str = "base"

    def chunk(self, text: str, metadata: dict | None = None) -> list[Chunk]:
        ...


class RecursiveChunker(Chunker):
    name = "recursive"

    def __init__(self, chunk_size: int = 1000, overlap: int = 200,
                 separators: list[str] | None = None) -> None: ...


class FixedSizeChunker(Chunker):
    name = "fixed"

    def __init__(self, size: int = 500, overlap: int = 50) -> None: ...


class SemanticChunker(Chunker):
    name = "semantic"

    def __init__(self, embedder: Any, threshold: float = 0.5) -> None: ...


class MarkdownChunker(Chunker):
    name = "markdown"

    def chunk(self, text: str, metadata: dict | None = None) -> list[Chunk]: ...
