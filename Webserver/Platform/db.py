"""Connection to the FinKosh platform database (SQL Server).

Configuration (no secrets in code):
  FINKOSH_MSSQL_DSN   full ODBC connection string, or
  FINANCE_MSSQL_DSN   reused with DATABASE= replaced by FINKOSH_DATABASE (default FinKosh).
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from typing import Any, Dict, Iterable, Iterator, List, Optional

from Agents.Env import load_env

load_env()


class PlatformDBError(RuntimeError):
    pass


def platform_dsn(database: Optional[str] = None) -> str:
    db = database or os.environ.get("AGENTSENA_DATABASE", os.environ.get("FINKOSH_DATABASE", "AgentSena")).strip() or "AgentSena"
    if not re.fullmatch(r"[A-Za-z0-9_]{1,100}", db):
        raise PlatformDBError("AGENTSENA_DATABASE must be a plain identifier.")
    dsn = os.environ.get("AGENTSENA_MSSQL_DSN", os.environ.get("FINKOSH_MSSQL_DSN", "")).strip()
    if dsn:
        return dsn if database is None else _with_database(dsn, db)
    base = os.environ.get("FINANCE_MSSQL_DSN", "").strip()
    if not base:
        raise PlatformDBError("Set FINKOSH_MSSQL_DSN (or FINANCE_MSSQL_DSN) in HarnessAgents/.env.")
    return _with_database(base, db)


def _with_database(dsn: str, db: str) -> str:
    if re.search(r"(?i)(^|;)\s*DATABASE\s*=", dsn):
        return re.sub(r"(?i)((?:^|;)\s*DATABASE\s*=)[^;]*", lambda m: m.group(1) + db, dsn)
    return dsn.rstrip(";") + f";DATABASE={db};"


class Tx:
    """One transaction. Rows come back as dicts; parameters are always bound (never formatted)."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def _run(self, sql: str, params: Iterable[Any]) -> Any:
        cur = self._conn.cursor()
        cur.execute(sql, tuple(params))
        return cur

    def all(self, sql: str, *params: Any) -> List[Dict[str, Any]]:
        cur = self._run(sql, params)
        if cur.description is None:
            return []
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def one(self, sql: str, *params: Any) -> Optional[Dict[str, Any]]:
        rows = self.all(sql, *params)
        return rows[0] if rows else None

    def scalar(self, sql: str, *params: Any) -> Any:
        cur = self._run(sql, params)
        row = cur.fetchone() if cur.description is not None else None
        return row[0] if row else None

    def execute(self, sql: str, *params: Any) -> int:
        return int(self._run(sql, params).rowcount)


class PlatformDB:
    def __init__(self, dsn: Optional[str] = None) -> None:
        self.dsn = dsn or platform_dsn()

    @contextmanager
    def tx(self) -> Iterator[Tx]:
        import pyodbc

        conn = pyodbc.connect(self.dsn, timeout=15, autocommit=False)
        try:
            yield Tx(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ping(self) -> bool:
        try:
            with self.tx() as t:
                return t.scalar("SELECT 1") == 1
        except Exception:
            return False


_db: Optional[PlatformDB] = None


def get_db() -> PlatformDB:
    global _db
    if _db is None:
        _db = PlatformDB()
    return _db
