from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from Agents.Memory.Embedding.Embedder import HashingEmbedder
from Agents.Memory.Embedding.TransformerEmbedder import TransformerEmbedder
from Agents.Memory.Retrieval.Hybrid import HybridWeights


_EMBEDDER_CACHE: dict = {}


@dataclass
class MemoryConfig:
    embedder: str = "transformer"
    embedder_dim: int = 512
    transformer_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    transformer_device: str = "cpu"
    hybrid: HybridWeights = field(default_factory=HybridWeights)
    writer_threshold: float = 0.5
    writer_min_novelty: float = 0.1
    writer_min_confidence: float = 0.5
    use_writer: bool = True
    supersede: bool = True
    consolidate_min_support: int = 2
    scope_gate: bool = True
    vector_store: str = "chroma"
    vector_store_path: str = ""
    vector_namespace: str = "memory"
    agent_id: str = "base"
    session_id: str = "default"

    def make_embedder(self):
        if self.embedder == "transformer":
            key = (self.transformer_model, self.transformer_device)
            if key not in _EMBEDDER_CACHE:
                try:
                    _EMBEDDER_CACHE[key] = TransformerEmbedder(
                        self.transformer_model, self.transformer_device)
                except Exception:
                    _EMBEDDER_CACHE[key] = None
            cached = _EMBEDDER_CACHE[key]
            if cached is not None:
                return cached
        return HashingEmbedder(self.embedder_dim)

    def index_dir_for(self, memory_file: str | Path) -> Path:
        """Default vector index dir: sibling of the agentmem.json file."""
        if self.vector_store_path:
            return Path(self.vector_store_path)
        return Path(memory_file).resolve().parent / "vector_index"
