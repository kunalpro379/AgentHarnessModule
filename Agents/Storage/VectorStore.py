"""Lightweight local vector database backed by SQLite for semantic memory & conversation retrieval."""
from __future__ import annotations

import json
import math
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional


_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def _embed_text(text: str) -> Dict[str, float]:
    """Compute a normalized sparse TF vector for fast local cosine similarity."""
    tokens = _TOKEN_RE.findall((text or "").lower())
    if not tokens:
        return {}
    counts = Counter(tokens)
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {k: v / norm for k, v in counts.items()}


def _cosine_similarity(v1: Dict[str, float], v2: Dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    if len(v1) > len(v2):
        v1, v2 = v2, v1
    return sum(val * v2.get(k, 0.0) for k, val in v1.items())


class LocalVectorStore:
    """SQLite-backed local vector store for session messages and agent memories."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), check_same_thread=False)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vectors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    namespace TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vectors_ns_sid ON vectors(namespace, session_id)"
            )
            conn.commit()

    def add(
        self,
        content: str,
        *,
        namespace: str = "conversation",
        session_id: str = "default_session",
        role: str = "user",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not content or not content.strip():
            return
        emb = _embed_text(content)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO vectors (namespace, session_id, role, content, embedding, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    namespace,
                    session_id,
                    role,
                    content,
                    json.dumps(emb),
                    json.dumps(metadata or {}, default=str),
                    time.time(),
                ),
            )
            conn.commit()

    def search(
        self,
        query: str,
        *,
        namespace: Optional[str] = None,
        session_id: Optional[str] = None,
        top_k: int = 5,
        min_score: float = 0.05,
    ) -> List[Dict[str, Any]]:
        q_emb = _embed_text(query)
        if not q_emb:
            return []

        clauses = []
        params: List[Any] = []
        if namespace:
            clauses.append("namespace = ?")
            params.append(namespace)
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT session_id, role, content, embedding, metadata, created_at FROM vectors {where_sql}",
                params,
            ).fetchall()

        scored: List[Dict[str, Any]] = []
        for sid, role, content, emb_raw, meta_raw, created_at in rows:
            try:
                emb = json.loads(emb_raw)
            except Exception:
                continue
            score = _cosine_similarity(q_emb, emb)
            if score >= min_score:
                scored.append(
                    {
                        "session_id": sid,
                        "role": role,
                        "content": content,
                        "score": round(score, 4),
                        "metadata": json.loads(meta_raw) if meta_raw else {},
                        "created_at": created_at,
                    }
                )

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]


class CogneeVectorAdapter:
    """Unified Storage adapter delegating 7-tier cognitive memory operations to CogneeMemoryBridge."""

    def __init__(self, workspace: Optional[Path | str] = None, memory_engine: Any = None) -> None:
        if memory_engine is None:
            from Agents.Memory.Engine import MemoryEngine

            memory_engine = MemoryEngine(workspace=workspace)
        self.engine = memory_engine

    def remember(
        self,
        user_id: str,
        text: str,
        *,
        memory_type: str = "semantic",
        session_id: str = "",
        due_label: str = "",
        priority: str = "normal",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self.engine.remember(
            user_id,
            text,
            memory_type=memory_type,
            session_id=session_id,
            due_label=due_label,
            priority=priority,
            metadata=metadata,
        )

    def recall(
        self,
        user_id: str,
        query: str,
        *,
        memory_type: Optional[str] = None,
        top_k: int = 8,
    ) -> Dict[str, Any]:
        return self.engine.recall(user_id, query, memory_type=memory_type, top_k=top_k)

    def improve(self, user_id: str) -> Dict[str, Any]:
        return self.engine.improve(user_id)

    def graph(self, user_id: str) -> Dict[str, Any]:
        return self.engine.get_memory_graph(user_id)

