# agentverse/rag

Retrieval-Augmented Generation pipeline — fully library-owned.

| File | Contents |
|---|---|
| `pipeline.py` | `RAGPipeline` facade — `ingest_text/file/stream`, `retrieve`, `retrieve_and_stuff`, `delete_document`, `stats`. |
| `chunker.py` | `Chunker` base + `RecursiveChunker`, `FixedSizeChunker`, `SemanticChunker`, `MarkdownChunker` (Strategy). |
| `retriever.py` | `Retriever` base + `DenseRetriever`, `BM25Retriever`, `HybridRetriever` (RRF fusion) + `Reranker` variants. |
| `factory.py` | `RAGFactory` — assembles a pipeline from `RAGConfig`. |

Flow: `ingest → chunk → embed → upsert(VectorStore)`;
`query → embed → retrieve(top_k) → rerank → stuff into prompt`.

Pluggable points: chunker strategy, retriever strategy, reranker,
embedder (usually the LLM provider's `.embed()`), vector store.
