"""Multi-dimensional analysis: a structured spec becomes one governed SQL query.

    spec = {
      "dataset": "orders",
      "measures":   [{"column": "amount", "agg": "sum", "as": "revenue"}, {"agg": "count"}],
      "dimensions": ["region", {"column": "order_date", "grain": "month"}],
      "filters":    [{"column": "status", "op": "in", "value": ["paid", "shipped"]}],
      "mode":   "group" | "rollup" | "cube" | "pivot",   # rollup/cube add subtotals and a grand total
      "pivot":  "product",                              # mode=pivot: values of this column become columns
      "compare": "share" | "growth" | "rank" | None,    # % of total / change vs previous period / rank
      "top_n": 10, "sort": "-revenue", "limit": 500,
    }

Identifiers are checked against the dataset's catalog schema and quoted; values are SQL literals built by sqlglot.
The SQL then goes through ``AnalyticsEngine.execute`` (tenant scoping, read-only checks, caps), so this layer
adds no new way to reach data.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlglot import exp

from Agents.DataEngine.Analytics.engine import SqlRejected

AGGS = {"sum": "SUM({c})", "avg": "AVG({c})", "mean": "AVG({c})", "min": "MIN({c})", "max": "MAX({c})",
        "count": "COUNT({c})", "count_distinct": "COUNT(DISTINCT {c})", "median": "MEDIAN({c})",
        "p90": "QUANTILE_CONT({c}, 0.9)", "p10": "QUANTILE_CONT({c}, 0.1)", "stddev": "STDDEV_SAMP({c})"}
GRAINS = ("day", "week", "month", "quarter", "year")
OPS = {"=": "=", "==": "=", "!=": "<>", "<>": "<>", ">": ">", ">=": ">=", "<": "<", "<=": "<="}
MODES = ("group", "rollup", "cube", "pivot")
MAX_DIMS = 4
MAX_MEASURES = 6
MAX_PIVOT_VALUES = 20
TOTAL = "(all)"


def _q(name: str) -> str:
    return exp.to_identifier(name, quoted=True).sql(dialect="duckdb")


def _lit(v: Any) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return exp.Literal.number(v).sql(dialect="duckdb")
    return exp.Literal.string(str(v)).sql(dialect="duckdb")


def _alias_ok(a: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9_]+", "_", str(a).lower()).strip("_")[:40]
    return s or "value"


class CubeBuilder:
    def __init__(self, engine: Any) -> None:
        self.engine = engine                     # DataEngine (catalog + analytics)

    # ------------------------------------------------------------- schema
    def _columns(self, tenant: str, dataset: str) -> Dict[str, str]:
        ds = self.engine.catalog.get_dataset(tenant, str(dataset or "").lower())
        if ds is None:
            raise SqlRejected(f"Unknown dataset {dataset!r}. Call list_datasets.")
        latest = self.engine.catalog.latest_version(ds["dataset_id"])
        return {c["name"]: c.get("dtype") or "string" for c in self.engine.catalog.columns(ds["dataset_id"],
                                                                                         latest["version"])}

    @staticmethod
    def _col(cols: Dict[str, str], name: Any, what: str) -> str:
        n = str(name or "").strip().lower()
        if n not in cols:
            raise SqlRejected(f"{what} {name!r} is not a column; columns are {sorted(cols)[:40]}")
        return n

    # ------------------------------------------------------------- build
    def build(self, tenant: str, spec: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        if not isinstance(spec, dict):
            raise SqlRejected("spec must be an object")
        dataset = str(spec.get("dataset") or "").lower()
        cols = self._columns(tenant, dataset)
        mode = str(spec.get("mode") or "group").lower()
        if mode not in MODES:
            raise SqlRejected(f"mode must be one of {MODES}")

        dims: List[Tuple[str, str]] = []          # (sql expression, output alias)
        time_alias: Optional[str] = None
        for d in (spec.get("dimensions") or [])[:MAX_DIMS + 1]:
            if isinstance(d, str):
                d = {"column": d}
            c = self._col(cols, d.get("column"), "dimension")
            grain = str(d.get("grain") or "").lower()
            if grain:
                if grain not in GRAINS:
                    raise SqlRejected(f"grain must be one of {GRAINS}")
                if cols[c] not in ("timestamp", "date"):
                    raise SqlRejected(f"grain needs a date column; {c} is {cols[c]}")
                alias = f"{c}_{grain}"
                dims.append((f"CAST(DATE_TRUNC('{grain}', {_q(c)}) AS DATE)", alias))
                time_alias = time_alias or alias
            else:
                dims.append((_q(c), c))
                if cols[c] in ("timestamp", "date"):
                    time_alias = time_alias or c
        if len(dims) > MAX_DIMS:
            raise SqlRejected(f"at most {MAX_DIMS} dimensions")

        measures: List[Tuple[str, str]] = []
        for m in (spec.get("measures") or [{"agg": "count"}])[:MAX_MEASURES + 1]:
            if isinstance(m, str):
                m = {"column": m, "agg": "sum"}
            agg = str(m.get("agg") or "sum").lower()
            if agg not in AGGS:
                raise SqlRejected(f"agg must be one of {sorted(AGGS)}")
            if agg == "count" and not m.get("column"):
                expr, default = "COUNT(*)", "row_count"
            else:
                c = self._col(cols, m.get("column"), "measure")
                if agg not in ("count", "count_distinct", "min", "max") and cols[c] not in ("integer", "double"):
                    raise SqlRejected(f"{agg} needs a numeric column; {c} is {cols[c]}")
                expr, default = AGGS[agg].format(c=_q(c)), f"{agg}_{c}"
            measures.append((expr, _alias_ok(m.get("as") or default)))
        if len(measures) > MAX_MEASURES:
            raise SqlRejected(f"at most {MAX_MEASURES} measures")
        if len({a for _, a in dims} | {a for _, a in measures}) != len(dims) + len(measures):
            raise SqlRejected("dimension and measure names must be unique; set 'as' on measures")

        where = self._where(cols, spec.get("filters") or [])
        src = dataset                     # catalog dataset names are plain lowercase identifiers (sql_name)
        if mode == "pivot":
            return self._pivot(tenant, cols, dataset, dims, measures, where, spec)

        dim_sel = [f"{e} AS {_q(a)}" for e, a in dims]
        if mode in ("rollup", "cube") and dims:
            dim_sel = [f"CASE WHEN GROUPING({e}) = 1 THEN '{TOTAL}' ELSE CAST({e} AS VARCHAR) END AS {_q(a)}"
                       for e, a in dims]
        select = dim_sel + [f"{e} AS {_q(a)}" for e, a in measures]
        group = ""
        if dims:
            keys = ", ".join(e for e, _ in dims)
            group = {"group": f" GROUP BY {keys}", "rollup": f" GROUP BY ROLLUP ({keys})",
                     "cube": f" GROUP BY CUBE ({keys})"}[mode]
        inner = f"SELECT {', '.join(select)} FROM {src}{where}{group}"

        compare = str(spec.get("compare") or "").lower()
        first = measures[0][1]
        outer_extra: List[str] = []
        if compare == "share":
            if mode != "group":
                raise SqlRejected("compare=share works with mode=group (subtotal rows would be counted twice)")
            outer_extra.append(f"ROUND(100.0 * {_q(first)} / NULLIF(SUM({_q(first)}) OVER (), 0), 2) "
                               f"AS {_q(first + '_share_pct')}")
        elif compare == "growth":
            if time_alias is None:
                raise SqlRejected("compare=growth needs a date dimension (e.g. {'column': 'date', 'grain': 'month'})")
            others = [a for _, a in dims if a != time_alias]
            part = f"PARTITION BY {', '.join(_q(a) for a in others)} " if others else ""
            prev = f"LAG({_q(first)}) OVER ({part}ORDER BY {_q(time_alias)})"
            outer_extra.append(f"ROUND(100.0 * ({_q(first)} - {prev}) / NULLIF(ABS({prev}), 0), 2) "
                               f"AS {_q(first + '_growth_pct')}")
        elif compare == "rank":
            outer_extra.append(f"RANK() OVER (ORDER BY {_q(first)} DESC) AS {_q(first + '_rank')}")
        elif compare:
            raise SqlRejected("compare must be share, growth or rank")

        order = self._order(spec, dims, measures, time_alias, compare)
        limit = max(1, min(int(spec.get("top_n") or spec.get("limit") or 500), 5000))
        if outer_extra:
            sql = f"WITH base AS ({inner}) SELECT *, {', '.join(outer_extra)} FROM base{order} LIMIT {limit}"
        else:
            sql = f"{inner}{order} LIMIT {limit}"
        return sql, {"dataset": dataset, "mode": mode, "dimensions": [a for _, a in dims],
                     "measures": [a for _, a in measures], "time": time_alias, "compare": compare or None}

    def _where(self, cols: Dict[str, str], filters: Sequence[Any]) -> str:
        parts: List[str] = []
        for f in list(filters)[:12]:
            if not isinstance(f, dict):
                raise SqlRejected("each filter is {column, op, value}")
            c = _q(self._col(cols, f.get("column"), "filter"))
            op = str(f.get("op") or "=").lower()
            v = f.get("value")
            if op in OPS:
                parts.append(f"{c} {OPS[op]} {_lit(v)}")
            elif op in ("in", "not_in"):
                vals = v if isinstance(v, list) else [v]
                if not vals:
                    raise SqlRejected("in needs a non-empty list")
                parts.append(f"{c} {'NOT IN' if op == 'not_in' else 'IN'} ({', '.join(_lit(x) for x in vals[:200])})")
            elif op == "between":
                if not (isinstance(v, list) and len(v) == 2):
                    raise SqlRejected("between needs [low, high]")
                parts.append(f"{c} BETWEEN {_lit(v[0])} AND {_lit(v[1])}")
            elif op == "contains":
                parts.append(f"CAST({c} AS VARCHAR) ILIKE {_lit('%' + str(v).replace('%', '').replace('_', '') + '%')}")
            elif op in ("is_null", "not_null"):
                parts.append(f"{c} IS {'NOT ' if op == 'not_null' else ''}NULL")
            else:
                raise SqlRejected("op must be one of =, !=, >, >=, <, <=, in, not_in, between, contains, is_null, not_null")
        return f" WHERE {' AND '.join(parts)}" if parts else ""

    @staticmethod
    def _order(spec: Dict[str, Any], dims, measures, time_alias, compare) -> str:
        sort = str(spec.get("sort") or "")
        names = {a for _, a in dims} | {a for _, a in measures}
        if sort:
            key = sort.lstrip("-+")
            if key not in names:
                # Agents often sort by the source column ("total_exposure_post_crm") instead of the alias they gave it
                # ("total_exposure"), or by "count": map those; anything else falls back to the default order.
                by_source = {str(m.get("column") or ""): str(m.get("as") or "") for m in (spec.get("measures") or [])
                             if isinstance(m, dict)}
                by_source.update({str(d.get("column") or ""): str(d.get("as") or d.get("column") or "")
                                  for d in (spec.get("dimensions") or []) if isinstance(d, dict)})
                alias = by_source.get(key) or next((a for a in names if a.lower() == key.lower()), "")
                if not alias and key.lower() in ("count", "n", "rows"):
                    alias = next((a for _, a in measures if "count" in a.lower()), "")
                key = alias if alias in names else ""
            if key:
                return f" ORDER BY {_q(key)} {'DESC' if sort.startswith('-') else 'ASC'}"
        if time_alias:
            return f" ORDER BY {_q(time_alias)}"
        return f" ORDER BY {_q(measures[0][1])} DESC NULLS LAST" if measures else ""

    def _pivot(self, tenant, cols, dataset, dims, measures, where, spec) -> Tuple[str, Dict[str, Any]]:
        pcol = self._col(cols, spec.get("pivot"), "pivot")
        if len(measures) != 1:
            raise SqlRejected("pivot takes exactly one measure")
        vals = self.engine.analytics.execute(
            tenant, f"SELECT DISTINCT CAST({_q(pcol)} AS VARCHAR) AS v FROM {dataset}{where} "
                    f"ORDER BY 1 LIMIT {MAX_PIVOT_VALUES + 1}")["rows"]
        values = [r[0] for r in vals if r[0] is not None]
        if len(values) > MAX_PIVOT_VALUES:
            raise SqlRejected(f"{pcol} has more than {MAX_PIVOT_VALUES} values; filter it or pick another column")
        expr, alias = measures[0]
        cells = []
        for v in values:
            cond = f"CAST({_q(pcol)} AS VARCHAR) = {_lit(v)}"
            cell = f"{expr} FILTER (WHERE {cond})"
            cells.append(f"{cell} AS {_q(_alias_ok(v))}")
        select = [f"{e} AS {_q(a)}" for e, a in dims] + cells + [f"{expr} AS {_q('total')}"]
        group = f" GROUP BY {', '.join(e for e, _ in dims)}" if dims else ""
        limit = max(1, min(int(spec.get("limit") or 500), 5000))
        order = f" ORDER BY {_q('total')} DESC" if dims else ""
        sql = f"SELECT {', '.join(select)} FROM {dataset}{where}{group}{order} LIMIT {limit}"
        return sql, {"dataset": dataset, "mode": "pivot", "dimensions": [a for _, a in dims], "pivot": pcol,
                     "pivot_values": values, "measures": [alias]}

    # ------------------------------------------------------------- run
    def run(self, tenant: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        sql, meta = self.build(tenant, spec)
        res = self.engine.analytics.execute(tenant, sql)
        return {**res, "analysis": meta}

    def profile(self, tenant: str, dataset: str, top: int = 5) -> Dict[str, Any]:
        """Per column: nulls, distinct, min/max/mean for numbers and dates, most frequent values for text."""
        cols = self._columns(tenant, dataset)
        name = str(dataset).lower()
        parts = ["COUNT(*) AS n"]
        for c, t in cols.items():
            q = _q(c)
            parts.append(f"COUNT(*) - COUNT({q}) AS {_q(c + '__nulls')}")
            parts.append(f"APPROX_COUNT_DISTINCT({q}) AS {_q(c + '__distinct')}")
            if t in ("integer", "double"):
                parts += [f"MIN({q}) AS {_q(c + '__min')}", f"MAX({q}) AS {_q(c + '__max')}",
                          f"ROUND(AVG({q}), 4) AS {_q(c + '__mean')}"]
            elif t in ("timestamp", "date"):
                parts += [f"MIN({q}) AS {_q(c + '__min')}", f"MAX({q}) AS {_q(c + '__max')}"]
        res = self.engine.analytics.execute(tenant, f"SELECT {', '.join(parts)} FROM {name}")
        row = dict(zip(res["columns"], res["rows"][0])) if res["rows"] else {}
        out: List[Dict[str, Any]] = []
        for c, t in cols.items():
            item: Dict[str, Any] = {"column": c, "type": t, "nulls": row.get(f"{c}__nulls"),
                                    "distinct": row.get(f"{c}__distinct")}
            for k in ("min", "max", "mean"):
                if f"{c}__{k}" in row:
                    item[k] = row[f"{c}__{k}"]
            if t == "string" and len(out) < 20:
                top_rows = self.engine.analytics.execute(
                    tenant, f"SELECT {_q(c)} AS v, COUNT(*) AS n FROM {name} GROUP BY 1 ORDER BY 2 DESC "
                            f"LIMIT {max(1, min(int(top), 10))}")["rows"]
                item["top_values"] = [{"value": v, "count": n} for v, n in top_rows]
            out.append(item)
        return {"dataset": name, "rows": row.get("n", 0), "columns": out}
