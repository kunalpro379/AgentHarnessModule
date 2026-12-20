"""General reusable SQL / Database inspection and read-only query tools for FinKosh Agents."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry

_FORBIDDEN_SQL = re.compile(
    r"\b(DROP|TRUNCATE|ALTER|EXEC|EXECUTE|SHUTDOWN|GRANT|REVOKE|MERGE|INSERT|UPDATE|DELETE|CREATE|REPLACE|ATTACH|DETACH)\b",
    re.I,
)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\[\]]{0,127}$")


@dataclass(frozen=True)
class SqlSafetyResult:
    ok: bool
    reason: str = ""
    normalized_sql: str = ""


class SqlSafetyPolicy:
    """Validates read-only SQL queries and optional table allowlists."""

    def __init__(
        self,
        *,
        allowed_tables: Optional[Sequence[str]] = None,
        allowed_prefixes: Optional[Sequence[str]] = None,
        max_rows: int = 200,
    ) -> None:
        self.allowed_tables = {t.lower() for t in (allowed_tables or ())}
        self.allowed_prefixes = tuple(p.lower() for p in (allowed_prefixes or ()))
        self.max_rows = max(1, min(int(max_rows or 200), 1000))

    def validate_query(self, sql: str) -> SqlSafetyResult:
        stmt = (sql or "").strip()
        if not stmt:
            return SqlSafetyResult(False, "SQL query cannot be empty.")
        # Strip a single trailing semicolon, disallow internal statement chaining
        if stmt.endswith(";"):
            stmt = stmt[:-1].strip()
        if ";" in stmt:
            return SqlSafetyResult(False, "Multiple SQL statements are not permitted.")
        if _FORBIDDEN_SQL.search(stmt):
            return SqlSafetyResult(False, "Only read-only SELECT/WITH queries without DDL/DML are permitted.")
        upper = stmt.lstrip("(").upper()
        if not (upper.startswith("SELECT") or upper.startswith("WITH")):
            return SqlSafetyResult(False, "Query must start with SELECT or WITH.")
        return SqlSafetyResult(True, normalized_sql=stmt)

    def is_table_allowed(self, table_name: str) -> bool:
        parts = [p.strip().strip("[]\"'`") for p in (table_name or "").split(".") if p.strip()]
        if not parts:
            return False
        t = ".".join(parts).lower()
        short = parts[-1].lower()
        if self.allowed_tables and (t in self.allowed_tables or short in self.allowed_tables):
            return True
        if self.allowed_prefixes and any(short.startswith(p) or t.startswith(p) for p in self.allowed_prefixes):
            return True
        return not self.allowed_tables and not self.allowed_prefixes


class BaseSqlTool:
    """Dialect-aware general SQL/DB toolkit reusable across FinKosh & domain usecases."""

    def __init__(
        self,
        *,
        query_fn: Callable[[str, Tuple[Any, ...]], List[Dict[str, Any]]],
        backend: str = "mssql",
        safety_policy: Optional[SqlSafetyPolicy] = None,
        domain_name: str = "general",
    ) -> None:
        self._query_fn = query_fn
        self.backend = (backend or "mssql").strip().lower()
        self.safety = safety_policy or SqlSafetyPolicy()
        self.domain_name = domain_name

    def list_tables(self, *, prefix: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.backend == "mssql":
            rows = self._query_fn(
                "SELECT TABLE_SCHEMA AS schema_name, TABLE_NAME AS table_name, TABLE_TYPE AS table_type "
                "FROM INFORMATION_SCHEMA.TABLES ORDER BY TABLE_SCHEMA, TABLE_NAME",
                (),
            )
        elif self.backend == "postgres":
            rows = self._query_fn(
                "SELECT table_schema AS schema_name, table_name, table_type "
                "FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema') "
                "ORDER BY table_schema, table_name",
                (),
            )
        else:
            rows = self._query_fn(
                "SELECT 'main' AS schema_name, name AS table_name, type AS table_type "
                "FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY name",
                (),
            )
        pfx = (prefix or "").strip().lower()
        out: List[Dict[str, Any]] = []
        for r in rows:
            tname = str(r.get("table_name") or "")
            if not self.safety.is_table_allowed(tname):
                continue
            if pfx and not tname.lower().startswith(pfx):
                continue
            out.append(r)
        return out

    def describe_table(self, table_name: str) -> Dict[str, Any]:
        parts = [p.strip().strip("[]\"'`") for p in (table_name or "").split(".") if p.strip()]
        clean = ".".join(parts)
        if not clean or not _IDENT_RE.match(clean):
            return {"error": f"Invalid table identifier: {table_name!r}. Call sql_list_tables for valid names."}
        if not self.safety.is_table_allowed(clean):
            return {"error": f"Table {table_name!r} is outside the allowed scope for {self.domain_name}. "
                             "Call sql_list_tables for valid names."}
        short = parts[-1]
        try:
            if self.backend in ("mssql", "postgres"):
                ph = "?"
                cols = self._query_fn(
                    "SELECT COLUMN_NAME AS column_name, DATA_TYPE AS data_type, IS_NULLABLE AS is_nullable "
                    f"FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = {ph} ORDER BY ORDINAL_POSITION",
                    (short,),
                )
            else:
                cols = self._query_fn(f'PRAGMA table_info("{short}")', ())
        except Exception as exc:
            return {"error": f"describe failed for {table_name!r}: {exc}"}
        if not cols:
            return {"error": f"Table {table_name!r} not found. Call sql_list_tables for valid names."}
        return {"table": clean, "backend": self.backend, "columns": cols}

    def run_select(
        self,
        sql: str,
        params: Iterable[Any] = (),
        *,
        max_rows: Optional[int] = None,
    ) -> Dict[str, Any]:
        check = self.safety.validate_query(sql)
        if not check.ok:
            return {"error": check.reason, "rows": [], "row_count": 0}
        stmt = check.normalized_sql
        if self.backend == "mssql":
            # Models often write MySQL/Postgres "LIMIT n [OFFSET m]"; SQL Server needs TOP / OFFSET-FETCH.
            m_off = re.search(r"\bLIMIT\s+(\d+)\s+OFFSET\s+(\d+)\s*$", stmt, re.I)
            if m_off and re.search(r"\bORDER\s+BY\b", stmt, re.I):
                n, off = int(m_off.group(1)), int(m_off.group(2))
                stmt = f"{stmt[: m_off.start()].rstrip()} OFFSET {off} ROWS FETCH NEXT {n} ROWS ONLY"
            elif m_off:
                stmt = stmt[: m_off.start()].rstrip() + f" LIMIT {int(m_off.group(1))}"
            m_lim = re.search(r"\bLIMIT\s+(\d+)\s*$", stmt, re.I)
            if m_lim:
                n = int(m_lim.group(1))
                stmt = stmt[: m_lim.start()].rstrip()
                if not re.match(r"^\s*SELECT\s+(?:DISTINCT\s+)?TOP\b", stmt, re.I):
                    stmt = re.sub(
                        r"^(\s*SELECT\s+(?:DISTINCT\s+)?)",
                        rf"\1TOP {n} ",
                        stmt,
                        count=1,
                        flags=re.I,
                    )
        limit = min(int(max_rows or self.safety.max_rows), self.safety.max_rows)
        t0 = time.perf_counter()
        try:
            rows = self._query_fn(stmt, tuple(params))
        except Exception as exc:
            msg = str(exc)
            hints = []
            if "Invalid object name" in msg or "no such table" in msg.lower():
                hints.append("Unknown table: call sql_list_tables and use the exact table name.")
            if "Invalid column name" in msg or "no such column" in msg.lower():
                hints.append("Unknown column: call sql_describe_table for the table first.")
            if self.backend == "mssql" and ("Incorrect syntax" in msg or "LIMIT" in stmt.upper()):
                hints.append("This is SQL Server: use SELECT TOP n ..., not LIMIT; no backticks.")
            return {"error": msg, "hint": " ".join(hints), "sql_executed": stmt, "rows": [], "row_count": 0}
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        truncated = len(rows) > limit
        sliced = rows[:limit]
        return {
            "backend": self.backend,
            "domain": self.domain_name,
            "row_count": len(sliced),
            "truncated": truncated,
            "latency_ms": elapsed_ms,
            "rows": sliced,
        }


def register_sql_tools(
    registry: ToolRegistry,
    *,
    sql_tool: BaseSqlTool,
    list_name: str = "sql_list_tables",
    describe_name: str = "sql_describe_table",
    query_name: str = "sql_query",
    risk: Risk = Risk.READ,
) -> None:
    """Register general SQL inspection and read-only query tools onto a ToolRegistry."""

    def _list_tables(ctx: ToolContext, prefix: str = "") -> ToolOutput:
        """List accessible database tables and views, optionally filtered by name prefix."""
        tables = sql_tool.list_tables(prefix=prefix or None)
        return ToolOutput(json.dumps({"tables": tables, "count": len(tables)}, ensure_ascii=False, default=str))

    def _describe_table(ctx: ToolContext, table_name: str) -> ToolOutput:
        """Inspect column names and data types for a database table."""
        info = sql_tool.describe_table(table_name)
        return ToolOutput(json.dumps(info, ensure_ascii=False, default=str), is_error="error" in info)

    def _query(ctx: ToolContext, sql: str, max_rows: int = 100) -> ToolOutput:
        """Execute a read-only SELECT/WITH SQL query against the configured database."""
        res = sql_tool.run_select(sql, max_rows=max_rows)
        return ToolOutput(json.dumps(res, ensure_ascii=False, default=str), is_error="error" in res)

    registry.register(_list_tables, name=list_name, risk=risk)
    registry.register(_describe_table, name=describe_name, risk=risk)
    registry.register(_query, name=query_name, risk=risk)
