"""Vector store adapters — one module per backend (qdrant.py, chroma.py, ...).

Each adapter imports its client lazily inside __init__ so optional deps
never break `import Agents`. Adapters self-register with
VectorStoreRegistry on import; `Databases.VectorDB.registry` triggers
eager loading of built-ins.
"""
