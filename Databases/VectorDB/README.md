# agentverse/vectordb

Vector store port + registry + adapter stubs.

| File | Contents |
|---|---|
| `base.py` | `VectorStore` Protocol (`upsert`, `query`, `delete`, `count`, `ping`), `VectorRecord`, `VectorQuery`; concrete stubs: `QdrantStore`, `ChromaStore`, `PgVectorStore`, `PineconeStore`, `WeaviateStore`, `FaissLocalStore`. |
| `registry.py` | `VectorStoreRegistry` — name → factory; caches instances per connection params. |
| `adapters/` | (future) one module per backend; each registers itself with the registry. |

Config reference: `RAGConfig.vector_store` names the adapter key;
connection params come from `agentverse.yaml`.
