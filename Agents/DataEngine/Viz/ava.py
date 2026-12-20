"""Chart recommendation with AVA (AntV), returning GPT-Vis configs the frontend renders.

AVA runs as its MCP server (``mcp-server-ava``, Node, pinned in ``Agent/MCP/ava``). Only its chart step is used:
the rows come from the governed DataEngine (tenant isolation, approved joins, row caps), never from AVA's own
loaders, and the model never gets AVA's file/SQL tools.

Light on CPU: the Node process starts on the first chart and stops after ``idle_s`` without use. Calls are
serialized (the server keeps one dataset per process, so two users' rows must never interleave). Only the
variables AVA needs are passed to the third-party process; database credentials and other secrets are not.
When AVA is missing, slow or fails, ``heuristic_chart`` builds a deterministic config so a chart still appears.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger("FinKosh.DataEngine.AVA")

AVA_DIR = Path(__file__).resolve().parents[2] / "MCP" / "ava"
CLI = AVA_DIR / "node_modules" / "mcp-server-ava" / "dist" / "cli.js"
MAX_ROWS = 300
MAX_COLS = 12
_PASS_ENV = ("PATH", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
             "PATHEXT", "COMSPEC")
_TIME_NAME = re.compile(r"(date|time|month|year|day|week|quarter|period)", re.I)
_TIME_VALUE = re.compile(r"^\d{4}([-/]\d{1,2}([-/]\d{1,2})?)?([ T]\d{2}:\d{2}.*)?$")
_SHARE = re.compile(r"\b(share|split|mix|composition|breakdown|proportion|percent|%)\b", re.I)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _records(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> List[Dict[str, Any]]:
    cols = list(columns)[:MAX_COLS]
    out = []
    for r in list(rows)[:MAX_ROWS]:
        rec = {}
        for i, c in enumerate(cols):
            v = r[i] if i < len(r) else None
            rec[c] = v if isinstance(v, (int, float, str, bool)) or v is None else str(v)
        out.append(rec)
    return out


def heuristic_chart(question: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> Dict[str, Any]:
    """Deterministic GPT-Vis config from column roles (time / category / measure)."""
    recs = _records(columns, rows)
    cols = list(columns)[:MAX_COLS]
    title = (question or "").strip()[:120] or "Result"
    if not recs:
        return {"chartType": "table", "config": {"type": "table", "data": [], "title": title}}
    numeric = [c for c in cols if all(_num(r[c]) is not None for r in recs if r[c] not in (None, ""))
               and any(r[c] not in (None, "") for r in recs)]
    dims = [c for c in cols if c not in numeric]
    timeish = [c for c in cols if _TIME_NAME.search(c) or all(_TIME_VALUE.match(str(r[c] or "")) for r in recs)]
    if len(recs) == 1 and len(numeric) == 1 and not dims:
        return {"chartType": "summary", "config": {"type": "table", "data": recs, "title": title}}
    if not numeric or len(cols) > 4:
        return {"chartType": "table", "config": {"type": "table", "data": recs, "title": title}}
    measure = numeric[-1]
    tdim = next((c for c in timeish if c != measure), None)
    others = [c for c in dims if c != tdim]
    if tdim is not None:
        data = [{"time": str(r[tdim]), "value": _num(r[measure]) or 0.0,
                 **({"group": str(r[others[0]])} if others else {})} for r in recs]
        data.sort(key=lambda d: d["time"])
        return {"chartType": "line", "config": {"type": "line", "data": data, "title": title,
                                                "axisXTitle": tdim, "axisYTitle": measure}}
    if not dims:
        return {"chartType": "table", "config": {"type": "table", "data": recs, "title": title}}
    cat = dims[0]
    group = dims[1] if len(dims) > 1 else None
    data = [{"category": str(r[cat]), "value": _num(r[measure]) or 0.0,
             **({"group": str(r[group])} if group else {})} for r in recs]
    if not group and len(data) <= 6 and _SHARE.search(question or ""):
        return {"chartType": "pie", "config": {"type": "pie", "data": data, "title": title}}
    kind = "bar" if len(data) > 12 or max(len(d["category"]) for d in data) > 14 else "column"
    cfg: Dict[str, Any] = {"type": kind, "data": data, "title": title, "axisXTitle": cat, "axisYTitle": measure}
    if group:
        cfg["group"] = True
    return {"chartType": kind, "config": cfg}


class AvaChartService:
    def __init__(self, *, llm: Any = None, idle_s: float = 600.0, timeout_s: float = 60.0, cache_size: int = 64,
                 cli: Path = CLI) -> None:
        self.llm = llm                      # LlmSettings (model, endpoint, api_key) of the agent
        self.idle_s = idle_s
        self.timeout_s = timeout_s
        self.cli = cli
        self._cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()       # one chart at a time: the server holds a single dataset
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._session: Any = None
        self._stack: Any = None
        self._last_used = 0.0
        self._idle_timer: Optional[threading.Timer] = None
        self.last_error = ""

    # ----------------------------------------------------------------- status
    def available(self) -> bool:
        return self.llm is not None and self.cli.exists() and shutil.which("node") is not None

    def status(self) -> Dict[str, Any]:
        return {"engine": "ava", "available": self.available(), "running": self._session is not None,
                "model": getattr(self.llm, "model", ""), "error": self.last_error}

    # -------------------------------------------------------------- lifecycle
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._loop.run_forever, name="ava-mcp", daemon=True)
            self._thread.start()
        return self._loop

    def _env(self) -> Dict[str, str]:
        env = {k: os.environ[k] for k in _PASS_ENV if k in os.environ}
        env.update({"OPENAI_API_KEY": self.llm.api_key, "OPENAI_BASE_URL": self.llm.endpoint,
                    "OPENAI_MODEL": self.llm.model, "AVA_MCP_MAX_ROWS": str(MAX_ROWS)})
        return env

    async def _open(self) -> None:
        from contextlib import AsyncExitStack

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        stack = AsyncExitStack()
        params = StdioServerParameters(command=shutil.which("node") or "node", args=[str(self.cli)], env=self._env())
        r, w = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(r, w))
        await session.initialize()
        self._stack, self._session = stack, session
        logger.info("AVA MCP server started")

    async def _close(self) -> None:
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            try:
                await stack.aclose()
            except Exception:
                pass

    def _arm_idle(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        self._idle_timer = threading.Timer(self.idle_s, self._idle_check)
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def _idle_check(self) -> None:
        if self._session is not None and time.time() - self._last_used >= self.idle_s and self._lock.acquire(False):
            try:
                asyncio.run_coroutine_threadsafe(self._close(), self._ensure_loop()).result(10)
                logger.info("AVA MCP server stopped after %.0fs idle", self.idle_s)
            except Exception:
                pass
            finally:
                self._lock.release()

    def shutdown(self) -> None:
        if self._loop is not None and self._session is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._close(), self._loop).result(10)
            except Exception:
                pass

    # ------------------------------------------------------------------- calls
    async def _visualize(self, question: str, data: List[Dict[str, Any]]) -> Dict[str, Any]:
        if self._session is None:
            await self._open()
        load = await self._session.call_tool("ava_load_data", {"source": {"type": "json", "data": data}})
        if getattr(load, "is_error", False):
            raise RuntimeError(load.content[0].text[:300] if load.content else "AVA could not load the rows")
        res = await self._session.call_tool("ava_visualize", {"question": question, "data": data})
        text = res.content[0].text if res.content else ""
        if getattr(res, "is_error", False):
            raise RuntimeError(text[:300] or "AVA returned an error")
        out = json.loads(text) if text.strip().startswith("{") else None
        if not isinstance(out, dict) or not isinstance(out.get("config"), (dict, str)):
            raise RuntimeError("AVA recommended no chart")
        return {"chartType": str(out.get("chartType") or ""), "config": out["config"]}

    def recommend(self, question: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> Dict[str, Any]:
        """``{"chartType", "config", "engine": "ava"|"heuristic", "note"?}`` for these rows. Never raises."""
        data = _records(columns, rows)
        if not data:
            return {**heuristic_chart(question, columns, rows), "engine": "heuristic"}
        key = hashlib.sha256(json.dumps([question, data], default=str, sort_keys=True).encode()).hexdigest()
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if not self.available():
            out = {**heuristic_chart(question, columns, rows), "engine": "heuristic",
                   "note": "AVA is not installed or no model is configured; used the built-in chart rules."}
        else:
            with self._lock:
                try:
                    fut = asyncio.run_coroutine_threadsafe(self._visualize(question or "Show this data", data),
                                                           self._ensure_loop())
                    out = {**fut.result(self.timeout_s), "engine": "ava"}
                    self.last_error = ""
                except Exception as exc:
                    self.last_error = f"{type(exc).__name__}: {exc}"[:300]
                    logger.warning("AVA chart failed, using heuristic: %s", self.last_error)
                    if "Timeout" in type(exc).__name__:
                        try:                                  # a stuck server is restarted on the next call
                            asyncio.run_coroutine_threadsafe(self._close(), self._ensure_loop()).result(10)
                        except Exception:
                            pass
                    out = {**heuristic_chart(question, columns, rows), "engine": "heuristic",
                           "note": "AVA could not chart this; used the built-in chart rules."}
                finally:
                    self._last_used = time.time()
                    self._arm_idle()
        self._cache[key] = out
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return out
