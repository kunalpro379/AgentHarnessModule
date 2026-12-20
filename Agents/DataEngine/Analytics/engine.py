"""Analytics engine: read-only DuckDB over a tenant's Parquet datasets.

Enforced here, not in prompts:
* one statement, SELECT/WITH/UNION only (parsed with sqlglot; the validated tree is what executes)
* only the calling tenant's dataset names are visible; no files, no table functions, no qualified names
* joins across datasets need an APPROVED relationship on the ON columns
* external access disabled and configuration locked before the query runs
* row cap, wall-clock timeout (interrupt), memory limit
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Set

import duckdb
import pyarrow.dataset as pads
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from Agents.DataEngine.Catalog.store import CatalogStore
from Agents.DataEngine.Lake.lake import DataLake
from Agents.DataEngine.Relationships.discovery import RelationshipDiscovery

_BLOCKED_FUNCS = {"glob", "getenv", "current_setting", "query", "query_table", "sniff_csv", "parquet_scan",
                  "csv_scan", "json_scan", "iceberg_scan", "delta_scan", "load_extension", "install"}
_BLOCKED_PREFIXES = ("read_", "pragma_", "duckdb_", "pg_", "sqlite_", "mysql_", "postgres_")


class SqlRejected(ValueError):
    """The statement violates an engine rule. The message is safe to show to the model."""


class AnalyticsEngine:
    def __init__(self, catalog: CatalogStore, lake: DataLake, relationships: RelationshipDiscovery, *,
                 row_cap: int = 1000, timeout_s: float = 30.0, memory_limit: str = "2GB", threads: int = 1) -> None:
        self.catalog = catalog
        self.lake = lake
        self.relationships = relationships
        self.row_cap = row_cap
        self.timeout_s = timeout_s
        self.memory_limit = memory_limit
        self.threads = threads

    # ------------------------------------------------------------- validation
    def validate(self, tenant_id: str, sql: str) -> tuple[exp.Expression, Set[str]]:
        tree, used, alias_map, ctes = self._validate_core(tenant_id, sql)
        self._check_joins(tenant_id, tree, used, alias_map)
        self._check_subqueries(tenant_id, tree, used, alias_map, ctes)
        return tree, used

    def _validate_core(self, tenant_id: str, sql: str) -> tuple[exp.Expression, Set[str], Dict[str, str], Set[str]]:
        """Every rule except the cross-dataset link checks: one read-only SELECT, no blocked functions, only this
        tenant's datasets by plain name."""
        text = (sql or "").strip().rstrip(";").strip()
        if not text:
            raise SqlRejected("SQL is empty.")
        try:
            stmts = [s for s in sqlglot.parse(text, read="duckdb") if s is not None]
        except ParseError as e:
            raise SqlRejected(f"SQL could not be parsed: {str(e)[:200]}") from None
        if len(stmts) != 1:
            raise SqlRejected("Exactly one SELECT statement is allowed.")
        tree = stmts[0]
        if not isinstance(tree, (exp.Select, exp.SetOperation)):
            raise SqlRejected("Only SELECT / WITH ... SELECT queries are allowed.")
        for node in tree.walk():
            n = node[0] if isinstance(node, tuple) else node
            if isinstance(n, (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Command,
                              exp.Copy, exp.Set, exp.Use, exp.Pragma, exp.Into)):
                raise SqlRejected("Only read-only queries are allowed.")
            if isinstance(n, exp.Func):
                fname = (n.name if isinstance(n, exp.Anonymous) else n.sql_name()).lower()
                if fname in _BLOCKED_FUNCS or fname.startswith(_BLOCKED_PREFIXES):
                    raise SqlRejected(f"Function {fname!r} is not allowed.")
        allowed = {d["name"].lower() for d in self.catalog.list_datasets(tenant_id)}
        ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
        used: Set[str] = set()
        alias_map: Dict[str, str] = {}
        for t in tree.find_all(exp.Table):
            if not isinstance(t.this, exp.Identifier) or t.args.get("db") or t.args.get("catalog"):
                raise SqlRejected("Only plain dataset names are allowed in FROM; no files, functions or schemas.")
            name = t.name.lower()
            if name in ctes:
                continue
            if name not in allowed:
                raise SqlRejected(f"Unknown dataset {t.name!r}. Call list_datasets for the datasets you can query.")
            used.add(name)
            alias_map[t.alias_or_name.lower()] = name
        # A query with no dataset (e.g. SELECT ... FROM (VALUES ...)) reads nothing: it only shapes literal values
        # the agent already has (figures quoted from a document) so they can be charted. Table functions, files
        # and settings are still blocked above, so this adds no way to reach data.
        return tree, used, alias_map, ctes

    # --------------------------------------------------- semi-joins / subqueries
    def _check_subqueries(self, tenant_id: str, tree: exp.Expression, used: Set[str], alias_map: Dict[str, str],
                          ctes: Set[str]) -> None:
        """IN / EXISTS / correlated scalar subqueries link datasets just like a JOIN, so they need the same approval."""
        if len(used) < 2:
            return
        approved = self.relationships.approved_pairs(tenant_id)

        def datasets_of(node: exp.Expression, direct_of: exp.Expression | None = None) -> Set[str]:
            found: Set[str] = set()
            for t in node.find_all(exp.Table):
                if direct_of is not None and t.find_ancestor(exp.Select) is not direct_of:
                    continue
                n = t.name.lower()
                found |= cte_map.get(n, set()) if n in ctes else ({n} if n in used else set())
            return found

        cte_map: Dict[str, Set[str]] = {}
        for _ in range(2):                                   # two passes resolve CTEs that reference earlier CTEs
            for c in tree.find_all(exp.CTE):
                cte_map[c.alias_or_name.lower()] = datasets_of(c.this)

        def resolve(qualifier: str, scope: Set[str]) -> str | None:
            q = (qualifier or "").lower()
            if q:
                ds = alias_map.get(q) or (next(iter(cte_map[q])) if len(cte_map.get(q, ())) == 1 else None)
                return ds
            return next(iter(scope)) if len(scope) == 1 else None

        def check_equalities(sel: exp.Expression, require_one: bool) -> None:
            seen_ok = False
            for eq in sel.find_all(exp.EQ):
                a, b = eq.this, eq.expression
                if isinstance(a, exp.Column) and isinstance(b, exp.Column):
                    da, db = resolve(a.table, set()), resolve(b.table, set())
                    if da and db and da != db:
                        if frozenset({(da, a.name.lower()), (db, b.name.lower())}) in approved:
                            seen_ok = True
                        else:
                            raise SqlRejected(f"Subquery links {da}.{a.name} and {db}.{b.name} without an approved relationship.")
            if require_one and not seen_ok:
                raise SqlRejected("A subquery over another dataset needs a qualified equality on an approved relationship.")

        for node in tree.find_all(exp.In, exp.Exists, exp.Subquery):
            if isinstance(node, exp.Subquery):
                if isinstance(node.parent, (exp.From, exp.Join, exp.CTE, exp.In, exp.Exists, exp.Table, exp.Lateral)):
                    continue
                sel, kind = node.this, "scalar"
            elif isinstance(node, exp.In):
                q = node.args.get("query")
                sel, kind = (q.this if isinstance(q, exp.Subquery) else q), "in"
            else:
                sub = node.this
                sel, kind = (sub.this if isinstance(sub, exp.Subquery) else sub), "exists"
            if not isinstance(sel, (exp.Select, exp.SetOperation)):
                continue
            inner = datasets_of(sel)
            outer_sel = node.find_ancestor(exp.Select)
            outer = datasets_of(outer_sel, outer_sel) if outer_sel is not None else set()
            if not inner or inner <= outer:
                continue
            if kind == "in":
                left = node.this
                first = sel.expressions[0] if isinstance(sel, exp.Select) and sel.expressions else None
                if isinstance(first, exp.Alias):
                    first = first.this
                if not (isinstance(left, exp.Column) and isinstance(first, exp.Column)):
                    raise SqlRejected("IN (subquery) over another dataset must compare two plain columns.")
                dl, dr = resolve(left.table, outer), resolve(first.table, inner)
                if not dl or not dr:
                    raise SqlRejected("Qualify the columns of an IN (subquery) over another dataset.")
                if dl != dr and frozenset({(dl, left.name.lower()), (dr, first.name.lower())}) not in approved:
                    raise SqlRejected(f"IN (subquery) links {dl}.{left.name} and {dr}.{first.name} without an approved relationship.")
            else:
                check_equalities(sel, require_one=(kind == "exists"))

    def _check_joins(self, tenant_id: str, tree: exp.Expression, used: Set[str], alias_map: Dict[str, str]) -> None:
        if len(used) < 2:
            return
        approved = self.relationships.approved_pairs(tenant_id)
        for j in tree.find_all(exp.Join):
            right = j.this
            rname = alias_map.get(right.alias_or_name.lower()) if isinstance(right, exp.Table) else None
            if rname is None:
                raise SqlRejected("Joins through subqueries or CTEs across datasets are not allowed; "
                                  "join the datasets directly on an approved relationship.")
            others = used - {rname}
            if not others:
                continue                                    # self-join of one dataset
            ok = False
            on, using = j.args.get("on"), j.args.get("using")
            if on is not None:
                for eq in on.find_all(exp.EQ):
                    left, rgt = eq.this, eq.expression
                    if isinstance(left, exp.Column) and isinstance(rgt, exp.Column) and left.table and rgt.table:
                        ld, rd = alias_map.get(left.table.lower()), alias_map.get(rgt.table.lower())
                        if ld and rd and ld != rd:
                            pair = frozenset({(ld, left.name.lower()), (rd, rgt.name.lower())})
                            if pair in approved:
                                ok = True
                            else:
                                raise SqlRejected(
                                    f"Join {ld}.{left.name} = {rd}.{rgt.name} has no approved relationship. "
                                    "Use propose_relationships and ask a human to approve it.")
            elif using:
                for ident in using:
                    col = ident.name.lower()
                    if any(frozenset({(o, col), (rname, col)}) in approved for o in others):
                        ok = True
                    else:
                        raise SqlRejected(f"JOIN USING ({col}) has no approved relationship.")
            if not ok:
                raise SqlRejected("Joins between datasets need a qualified ON a.col = b.col condition that matches "
                                  "an approved relationship.")

    # -------------------------------------------------------------- execution
    def execute(self, tenant_id: str, sql: str) -> Dict[str, Any]:
        tree, used = self.validate(tenant_id, sql)
        return self._run(tenant_id, tree, used)

    def execute_compiled(self, tenant_id: str, semantic_sql: str, compiled_sql: str) -> Dict[str, Any]:
        """Run SQL a semantic layer (WrenAI) compiled from `semantic_sql`.

        The semantic SQL is what the user or agent asked for, so it gets the full check, including approved joins.
        Wren rewrites each model as a projection subquery, which the plain join check cannot read, so the compiled
        SQL gets every other rule and must read exactly the same datasets. Wren can expand, never widen."""
        _sem_tree, sem_used = self.validate(tenant_id, semantic_sql)
        tree, used, _alias, _ctes = self._validate_core(tenant_id, compiled_sql)
        if used != sem_used:
            raise SqlRejected(f"Compiled SQL reads {sorted(used)} but the request reads {sorted(sem_used)}.")
        if len(used) < 2:
            self._check_joins(tenant_id, tree, used, _alias)
        return self._run(tenant_id, tree, used)

    def _run(self, tenant_id: str, tree: exp.Expression, used: Set[str]) -> Dict[str, Any]:
        safe_sql = tree.sql(dialect="duckdb")
        con = duckdb.connect(":memory:", config={"memory_limit": self.memory_limit, "threads": self.threads})
        timer = None
        try:
            for ds in self.catalog.list_datasets(tenant_id):
                if ds["name"].lower() in used:
                    # Lazy Arrow dataset: DuckDB pulls only the columns/row groups the query needs (projection
                    # and filter pushdown), so a large dataset is never loaded into memory as a whole.
                    con.register(ds["name"].lower(), pads.dataset(str(self.lake.locate(ds["path"])),
                                                                  format="parquet"))
            con.execute("SET enable_external_access=false")
            con.execute("SET lock_configuration=true")
            timer = threading.Timer(self.timeout_s, con.interrupt)
            timer.start()
            t0 = time.perf_counter()
            try:
                cur = con.execute(safe_sql)
                cols = [d[0] for d in cur.description]
                rows = cur.fetchmany(self.row_cap + 1)
            except duckdb.InterruptException:
                raise SqlRejected(f"Query exceeded the {self.timeout_s:.0f}s time limit.") from None
            except duckdb.Error as e:
                raise SqlRejected(f"Query failed: {str(e)[:300]}") from None
            truncated = len(rows) > self.row_cap
            rows = [list(r) for r in rows[: self.row_cap]]
            qid = self.catalog.save_query(tenant_id, safe_sql, cols, rows, truncated)
            return {"query_id": qid, "columns": cols, "rows": rows, "row_count": len(rows), "truncated": truncated,
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 2), "sql_executed": safe_sql}
        finally:
            if timer:
                timer.cancel()
            con.close()

    def preview(self, tenant_id: str, dataset: str, rows: int = 10) -> Dict[str, Any]:
        if self.catalog.get_dataset(tenant_id, dataset.lower()) is None:
            raise SqlRejected(f"Unknown dataset {dataset!r}.")
        n = max(1, min(int(rows), 100))
        return self.execute(tenant_id, f"SELECT * FROM {dataset.lower()} LIMIT {n}")
