"""Local SQL store for uploaded spreadsheets, so the agent computes totals/rankings exactly.

Vector search finds *which* sheet is relevant; this store answers *how much*.
Queries are read-only and restricted to the caller's organization's tables by a
SQLite authorizer, not by string checks.
"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_ROWS_RETURNED = 200
_NUMERIC = re.compile(r"^\s*[-+]?[\d,]*\.?\d+\s*$")


def _ident(s: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z_]+", "_", str(s)).strip("_").lower() or "col"
    return f"c_{s}" if s[0].isdigit() else s


class TabularStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS _registry (table_name TEXT PRIMARY KEY, org TEXT NOT NULL, "
                "document_id TEXT NOT NULL, title TEXT, sheet TEXT, columns_json TEXT, row_count INTEGER, created_at REAL)"
            )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------------ write
    def load_file(self, *, org: str, document_id: str, title: str, blob: bytes, suffix: str) -> List[Dict[str, Any]]:
        from Agents.RAG.Ingestion.spreadsheet import read_workbook, table_frames

        sheets = dict(table_frames(read_workbook(blob, suffix)))        # one SQL table per detected table
        out = []
        with self._lock, self._conn() as c:
            self._drop_document(c, document_id)
            for sheet, df in sheets.items():
                name = f"t_{_ident(org)}_{_ident(document_id)}_{_ident(sheet)}"[:120]
                cols, seen = [], set()
                for col in df.columns:
                    base = _ident(col)
                    n, i = base, 2
                    while n in seen:
                        n, i = f"{base}_{i}", i + 1
                    seen.add(n)
                    cols.append(n)
                values = df.astype(str).values.tolist()
                numeric = {
                    j for j in range(len(cols))
                    if values and sum(bool(_NUMERIC.match(r[j])) for r in values if r[j] != "") >= max(1, int(0.9 * sum(1 for r in values if r[j] != "")))
                }
                ddl = ", ".join(f'"{n}" {"REAL" if j in numeric else "TEXT"}' for j, n in enumerate(cols))
                c.execute(f'CREATE TABLE "{name}" ({ddl})')

                def conv(j: int, v: str) -> Any:
                    if j in numeric:
                        return float(v.replace(",", "")) if v.strip() else None
                    return v
                c.executemany(
                    f'INSERT INTO "{name}" VALUES ({", ".join("?" * len(cols))})',
                    [[conv(j, v) for j, v in enumerate(r)] for r in values],
                )
                schema = [{"name": n, "source": str(src), "type": "number" if j in numeric else "text"}
                          for j, (n, src) in enumerate(zip(cols, df.columns))]
                c.execute(
                    "INSERT INTO _registry VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (name, org, document_id, title, str(sheet), json.dumps(schema), len(values), time.time()),
                )
                out.append({"table": name, "sheet": str(sheet), "rows": len(values), "columns": schema})
            c.commit()
        return out

    def load_markdown_tables(
        self, *, org: str, document_id: str, title: str, markdown: str
    ) -> List[Dict[str, Any]]:
        """Parse Markdown tables (e.g. from marker-pdf) and store them in SQLite temp tables."""
        tables = self._parse_markdown_tables(markdown)
        if not tables:
            return []
        out: List[Dict[str, Any]] = []
        with self._lock, self._conn() as c:
            self._drop_document(c, document_id)
            for idx, (headers, rows) in enumerate(tables, start=1):
                sheet = f"table_{idx}"
                name = f"t_{_ident(org)}_{_ident(document_id)}_{sheet}"[:120]
                cols, seen = [], set()
                for col in headers:
                    base = _ident(col)
                    n, i = base, 2
                    while n in seen:
                        n, i = f"{base}_{i}", i + 1
                    seen.add(n)
                    cols.append(n)
                numeric = {
                    j for j in range(len(cols))
                    if rows and sum(bool(_NUMERIC.match(r[j])) for r in rows if r[j] != "") >= max(1, int(0.9 * sum(1 for r in rows if r[j] != "")))
                }
                ddl = ", ".join(f'"{n}" {"REAL" if j in numeric else "TEXT"}' for j, n in enumerate(cols))
                c.execute(f'CREATE TABLE "{name}" ({ddl})')

                def conv(j: int, v: str) -> Any:
                    if j in numeric:
                        return float(v.replace(",", "")) if v.strip() else None
                    return v

                c.executemany(
                    f'INSERT INTO "{name}" VALUES ({", ".join("?" * len(cols))})',
                    [[conv(j, v) for j, v in enumerate(r)] for r in rows],
                )
                schema = [{"name": n, "source": str(src), "type": "number" if j in numeric else "text"}
                          for j, (n, src) in enumerate(zip(cols, headers))]
                c.execute(
                    "INSERT INTO _registry VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (name, org, document_id, title, sheet, json.dumps(schema), len(rows), time.time()),
                )
                out.append({"table": name, "sheet": sheet, "rows": len(rows), "columns": schema})
            c.commit()
        return out

    @staticmethod
    def _parse_markdown_tables(markdown: str) -> List[tuple[List[str], List[List[str]]]]:
        """Extract (headers, rows) pairs from GitHub-flavored Markdown tables."""
        lines = (markdown or "").splitlines()
        results: List[tuple[List[str], List[List[str]]]] = []
        i = 0
        sep_re = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
        while i < len(lines) - 1:
            if "|" in lines[i] and sep_re.match(lines[i + 1]):
                headers = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                i += 2
                rows: List[List[str]] = []
                while i < len(lines) and "|" in lines[i] and not sep_re.match(lines[i]):
                    cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    if len(cells) < len(headers):
                        cells.extend([""] * (len(headers) - len(cells)))
                    elif len(cells) > len(headers):
                        cells = cells[: len(headers)]
                    rows.append(cells)
                    i += 1
                if headers and rows:
                    results.append((headers, rows))
                continue
            i += 1
        return results

    def _drop_document(self, c: sqlite3.Connection, document_id: str) -> None:
        for r in c.execute("SELECT table_name FROM _registry WHERE document_id = ?", (document_id,)).fetchall():
            c.execute(f'DROP TABLE IF EXISTS "{r["table_name"]}"')
        c.execute("DELETE FROM _registry WHERE document_id = ?", (document_id,))

    def drop_document(self, document_id: str) -> None:
        with self._lock, self._conn() as c:
            self._drop_document(c, document_id)
            c.commit()

    # ------------------------------------------------------------------ read
    def tables(self, org: Optional[str] = None, document_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM _registry ORDER BY created_at DESC").fetchall()
        out = []
        for r in rows:
            if org is not None and r["org"] != org:
                continue
            if document_ids is not None and r["document_id"] not in document_ids:
                continue
            out.append({"table": r["table_name"], "org": r["org"], "document_id": r["document_id"],
                        "title": r["title"], "sheet": r["sheet"], "row_count": r["row_count"],
                        "columns": json.loads(r["columns_json"] or "[]")})
        return out

    def query(self, sql: str, *, allowed_tables: List[str]) -> Dict[str, Any]:
        """Run one read-only SELECT that may touch only ``allowed_tables``."""
        stmt = sql.strip().rstrip(";")
        if ";" in stmt:
            raise ValueError("Only one statement is allowed.")
        allowed = set(allowed_tables)

        def auth(action: int, a1: Any, a2: Any, db: Any, src: Any) -> int:
            if action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_FUNCTION:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ:
                return sqlite3.SQLITE_OK if a1 in allowed else sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_DENY

        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=10)
        try:
            conn.set_authorizer(auth)
            conn.set_progress_handler(lambda: 1 if time.perf_counter() - t0 > 5 else 0, 10000)
            t0 = time.perf_counter()
            try:
                cur = conn.execute(stmt)
            except sqlite3.DatabaseError as exc:
                raise ValueError(f"Query rejected: {exc}") from exc
            cols = [d[0] for d in cur.description or []]
            rows = [dict(zip(cols, r)) for r in cur.fetchmany(MAX_ROWS_RETURNED + 1)]
        finally:
            conn.close()
        return {"columns": cols, "rows": rows[:MAX_ROWS_RETURNED], "truncated": len(rows) > MAX_ROWS_RETURNED}
