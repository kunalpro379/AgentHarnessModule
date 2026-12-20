"""RAGFactory — builds a RAGPipeline from RAGConfig.

Resolves: vector store (VectorStoreRegistry) → chunker → embedder
(LLM provider embeddings or standalone) → retriever → reranker.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from Services.RAG.Pipeline.pipeline import RAGPipeline

if TYPE_CHECKING:
    from Agents.Core.config import RAGConfig
    from Agents.Core.container import Container


class RAGFactory:
    def __init__(self, container: "Container") -> None:
        self.container = container

    async def create(self, cfg: "RAGConfig") -> RAGPipeline:
        """Full assembly. Store is shared/cached per (store_key, collection)."""
        ...
