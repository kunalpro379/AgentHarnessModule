"""Local SQLite store for knowledge chunk text.

Chunk text used to live in the central SQL database (``knowledge_chunks``), together with
an unused JSON copy of every embedding. That table filled the MSSQL filegroup, so chunk
text now lives in a local file next to the vault and the Chroma index:

    .agents/.harness/storage/knowledge/chunks.db

The central database keeps only the small ``knowledge_documents`` metadata rows (ACL,
approval, validity). Embeddings live only in Chroma.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    id              TEXT PRIMARY KEY,
    document_id     TEXT NOT NULL,
    chunk_index     INTEGER NOT NULL,
    page_number     INTEGER NOT NULL DEFAULT 1,
    section_heading TEXT NOT NULL DEFAULT '',
    content         TEXT NOT NULL,
    token_count     INTEGER NOT NULL DEFAULT 0,
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    UNIQUE (document_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(document_id);
"""


class LocalChunkStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def replace(self, document_id: str, rows: List[Dict[str, Any]]) -> None:
        """Atomically replace all chunks of one document."""
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
            c.executemany(
                "INSERT INTO chunks (id, document_id, chunk_index, page_number, section_heading, content, token_count, metadata_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        r["id"],
                        document_id,
                        int(r["chunk_index"]),
                        int(r.get("page_number") or 1),
                        str(r.get("section_heading") or ""),
                        str(r["content"]),
                        int(r.get("token_count") or 0),
                        str(r.get("metadata_json") or "{}"),
                    )
                    for r in rows
                ],
            )

    def get_for_documents(self, doc_ids: List[str]) -> List[Dict[str, Any]]:
        if not doc_ids:
            return []
        out: List[Dict[str, Any]] = []
        with self._conn() as c:
            # SQLite caps bound parameters; query in slices.
            for i in range(0, len(doc_ids), 500):
                part = doc_ids[i : i + 500]
                q = f"SELECT * FROM chunks WHERE document_id IN ({', '.join('?' for _ in part)}) ORDER BY document_id, chunk_index"
                out.extend(dict(r) for r in c.execute(q, part).fetchall())
        return out

    def documents_with_chunks(self, doc_ids: List[str]) -> set:
        if not doc_ids:
            return set()
        found: set = set()
        with self._conn() as c:
            for i in range(0, len(doc_ids), 500):
                part = doc_ids[i : i + 500]
                q = f"SELECT DISTINCT document_id FROM chunks WHERE document_id IN ({', '.join('?' for _ in part)})"
                found.update(r[0] for r in c.execute(q, part).fetchall())
        return found

    def delete(self, document_id: str) -> int:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,)).rowcount

    def update_chunk(self, document_id: str, chunk_id: str, content: str) -> Optional[Dict[str, Any]]:
        clean = (content or "").strip()
        if not clean:
            return None
        tok = max(1, len(clean.split()))
        with self._lock, self._conn() as c:
            cur = c.execute(
                "UPDATE chunks SET content = ?, token_count = ? WHERE document_id = ? AND id = ?",
                (clean, tok, document_id, chunk_id),
            )
            if cur.rowcount == 0:
                return None
            row = c.execute("SELECT * FROM chunks WHERE document_id = ? AND id = ?", (document_id, chunk_id)).fetchone()
            return dict(row) if row else None

    def delete_chunk(self, document_id: str, chunk_id: str) -> bool:
        with self._lock, self._conn() as c:
            cur = c.execute("DELETE FROM chunks WHERE document_id = ? AND id = ?", (document_id, chunk_id))
            return cur.rowcount > 0

    def count(self) -> int:
        with self._conn() as c:
            return int(c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
