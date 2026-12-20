"""In-process Cognee runtime. No Docker, no server.

* One dedicated thread owns an asyncio loop; Cognee is imported there, lazily (the import alone takes ~1 minute),
  so the web app never blocks and idle cost is zero until the first memory is written.
* The LLM is the agent's own model (OpenAI-compatible endpoint + key), passed in as plain settings.
* Embeddings come from the app's own local embedder (no model download, no API calls).
* Storage is file based (SQLite + LanceDB vectors + Ladybug graph) under ``root``. Each user is its own dataset, and
  Cognee keeps a separate graph/vector database per dataset, so one user's memory is never searched for another.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from Agents.Memory.MemoryEvents import MemoryEventBus

logger = logging.getLogger("Hyperflow.Memory.CogneeRuntime")


@dataclass
class LlmSettings:
    """The agent's LLM as Cognee needs it (OpenAI-compatible)."""
    model: str
    endpoint: str
    api_key: str

    @classmethod
    def from_agent_env(cls) -> Optional["LlmSettings"]:
        key = os.environ.get("NVIDIA_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
        model = os.environ.get("NEMOTRON_MODEL") or os.environ.get("HARNESS_MODEL") or ""
        if not model:
            try:
                import json
                from Agents.Paths import agents_dir
                cfg = agents_dir() / "config" / "runtime.json"
                data = json.loads(cfg.read_text(encoding="utf-8"))
                model = str(data.get("default_model") or "")
            except Exception:
                model = ""
        endpoint = os.environ.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1") if os.environ.get(
            "NVIDIA_API_KEY") else os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        return cls(model=model, endpoint=endpoint, api_key=key) if key and model else None


def dataset_for(user_id: str) -> str:
    """One Cognee dataset per user."""
    return "mem_" + re.sub(r"[^A-Za-z0-9_]", "_", str(user_id))[:56]


class _AppEmbeddingEngine:
    """Cognee EmbeddingEngine over the app's own embedder: local, offline, tiny."""

    def __init__(self, embedder: Any) -> None:
        self._e = embedder
        self.dimensions = int(getattr(embedder, "dim", 0) or len(self._embed(["x"])[0]))
        # Attributes Cognee's chunkers and gateway read from any engine.
        self.max_completion_tokens = 512
        self.model = "app-local-embedder"
        self.provider = "app"
        self.batch_size = 32
        self.tokenizer = None
        self.mock = False

    def _embed(self, texts: List[str]) -> List[List[float]]:
        if hasattr(self._e, "embed_batch"):                      # RAG embedders
            return [list(map(float, v)) for v in self._e.embed_batch(list(texts))]
        return [list(map(float, v)) for v in self._e.encode(list(texts)).tolist()]   # memory embedders

    async def embed_text(self, text: List[str]):
        from cognee.infrastructure.databases.vector.embeddings.EmbeddingEngine import EmbeddingResult
        loop = asyncio.get_running_loop()
        vectors = await loop.run_in_executor(None, lambda: self._embed(list(text)))
        return EmbeddingResult(vectors, tokens=sum(len(t.split()) for t in text))

    def get_vector_size(self) -> int:
        return self.dimensions

    def get_batch_size(self) -> int:
        return 32

    async def input_limit(self) -> Optional[int]:
        return 512


class Outbox:
    """Durable queue of memories not yet built into the graph. Survives a restart: rows are deleted only after
    Cognee has really ingested them."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, "
                             "text TEXT, memory_type TEXT, memory_id TEXT, attempts INTEGER DEFAULT 0, created REAL)")
            self._db.commit()

    def add(self, user_id: str, text: str, memory_type: str, memory_id: str) -> bool:
        """False when the same text is already waiting for this user (no second LLM pass for a repeat)."""
        with self._lock:
            if self._db.execute("SELECT 1 FROM jobs WHERE user_id=? AND text=?", (user_id, text)).fetchone():
                return False
            self._db.execute("INSERT INTO jobs(user_id,text,memory_type,memory_id,created) VALUES(?,?,?,?,?)",
                             (user_id, text, memory_type, memory_id, time.time()))
            self._db.commit()
            return True

    def take(self, user_id: str, limit: int) -> List[tuple]:
        with self._lock:
            return self._db.execute("SELECT id,text,memory_type,memory_id,attempts FROM jobs WHERE user_id=? "
                                    "ORDER BY id LIMIT ?", (user_id, limit)).fetchall()

    def done(self, ids: List[int]) -> None:
        with self._lock:
            self._db.executemany("DELETE FROM jobs WHERE id=?", [(i,) for i in ids])
            self._db.commit()

    def failed(self, ids: List[int]) -> None:
        with self._lock:
            self._db.executemany("UPDATE jobs SET attempts=attempts+1 WHERE id=?", [(i,) for i in ids])
            self._db.commit()

    def drop_user(self, user_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM jobs WHERE user_id=?", (user_id,))
            self._db.commit()

    def count(self, user_id: str = "") -> int:
        with self._lock:
            if user_id:
                return self._db.execute("SELECT count(*) FROM jobs WHERE user_id=?", (user_id,)).fetchone()[0]
            return self._db.execute("SELECT count(*) FROM jobs").fetchone()[0]

    def users(self) -> List[str]:
        with self._lock:
            return [r[0] for r in self._db.execute("SELECT DISTINCT user_id FROM jobs")]


class CogneeRuntime:
    # Graph building costs LLM calls (tens of seconds each), so writes are batched: every memory a user adds within
    # FLUSH_DELAY_S goes into ONE add+cognify pass. MAX_BATCH forces an early flush; MAX_ATTEMPTS bounds retries.
    FLUSH_DELAY_S = 25.0
    MAX_BATCH = 12
    MAX_ATTEMPTS = 4
    SKIP_TYPES = ("working", "short_term")            # transient context: not worth an LLM pass
    MIN_CHARS = 8
    IDLE, LOADING, READY, ERROR, DISABLED = "idle", "loading", "ready", "error", "disabled"

    def __init__(self, root: str | Path, *, llm: Optional[LlmSettings], embedder: Any,
                 events: Optional[MemoryEventBus] = None, enabled: bool = True,
                 flush_delay_s: Optional[float] = None) -> None:
        self.root = Path(root)
        if flush_delay_s is not None:
            self.FLUSH_DELAY_S = float(flush_delay_s)
        self.llm = llm
        self.embedder = embedder
        self.events = events or MemoryEventBus()
        self.state = self.IDLE if enabled and llm is not None else self.DISABLED
        self.error = ""
        self.pending = 0
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._start_lock = threading.Lock()
        self._cognee: Any = None
        self._ready = threading.Event()
        self._default_user: Any = None
        self.outbox = Outbox(self.root / "outbox.sqlite")
        self.pending = self.outbox.count()
        self._timers: Dict[str, Any] = {}               # user -> TimerHandle (loop thread only)
        self._flush_lock: Optional[asyncio.Lock] = None   # created inside the loop
        self._load_lock: Optional[asyncio.Lock] = None
        if self.pending and self.available:             # unfinished writes from before a restart
            t = threading.Timer(30.0, self.recover)
            t.daemon = True
            t.start()

    # --------------------------------------------------------------- lifecycle
    @property
    def available(self) -> bool:
        return self.state in (self.IDLE, self.LOADING, self.READY)

    def _ensure_thread(self) -> None:
        with self._start_lock:
            if self._thread is not None:
                return
            self._loop = asyncio.new_event_loop()

            def run() -> None:
                asyncio.set_event_loop(self._loop)
                self._loop.run_forever()

            self._thread = threading.Thread(target=run, name="cognee-loop", daemon=True)
            self._thread.start()

    def _apply_env(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("TELEMETRY_DISABLED", "1")
        os.environ.setdefault("COGNEE_LOGGING_LEVEL", "WARNING")
        os.environ["LLM_PROVIDER"] = "custom"
        os.environ["LLM_MODEL"] = self.llm.model if "/" in self.llm.model and self.llm.model.startswith("openai/") \
            else f"openai/{self.llm.model}"
        os.environ["LLM_ENDPOINT"] = self.llm.endpoint
        os.environ["LLM_API_KEY"] = self.llm.api_key
        os.environ["DATA_ROOT_DIRECTORY"] = str(self.root / "data")
        os.environ["SYSTEM_ROOT_DIRECTORY"] = str(self.root / "system")
        os.environ["VECTOR_DB_PROVIDER"] = "lancedb"
        # One process-owned default user; isolation is per dataset (one per app user), which
        # with access control on also gives each dataset its own graph and vector database.
        os.environ.setdefault("ENABLE_BACKEND_ACCESS_CONTROL", "true")
        os.environ.setdefault("CACHING", "false")
        # The embedding settings only need to be self-consistent; the engine itself is replaced below.
        dim = int(getattr(self.embedder, "dim", 384) or 384)
        os.environ["EMBEDDING_PROVIDER"] = "fastembed"
        os.environ["EMBEDDING_MODEL"] = "app-local-embedder"
        os.environ["EMBEDDING_DIMENSIONS"] = str(dim)

    async def _load(self) -> None:
        """Load Cognee once; concurrent callers wait for the same load instead of importing twice."""
        if self.state == self.READY:
            return
        if self._load_lock is None:
            self._load_lock = asyncio.Lock()
        async with self._load_lock:
            if self.state != self.READY:
                await self._load_unlocked()

    async def _load_unlocked(self) -> None:
        self.state = self.LOADING
        self.events.publish("*", "runtime", state=self.state)
        self._apply_env()
        loop = asyncio.get_running_loop()

        def _import() -> Any:
            import sys

            import cognee  # the slow part: ~1 minute on first import
            engine = _AppEmbeddingEngine(self.embedder)

            def get_engine() -> Any:
                return engine
            # Every module that imported get_embedding_engine by name gets the app's embedder.
            for mod in list(sys.modules.values()):
                if getattr(mod, "__name__", "").startswith("cognee") and \
                        getattr(mod, "get_embedding_engine", None) is not None and mod.__dict__.get("get_embedding_engine") is not get_engine:
                    try:
                        mod.get_embedding_engine = get_engine
                    except Exception:
                        pass
            from cognee.infrastructure.databases.vector.embeddings import get_embedding_engine as gee_mod  # noqa: F401
            import cognee.infrastructure.databases.vector.embeddings.get_embedding_engine as gee_file
            gee_file.create_embedding_engine = lambda *a, **k: engine
            import cognee.infrastructure.llm.utils as llm_utils

            async def ok() -> int:                     # local embedder: nothing to connect to
                return engine.get_vector_size()
            llm_utils.test_embedding_connection = ok
            return cognee

        self._cognee = await loop.run_in_executor(None, _import)
        from cognee.modules.engine.operations.setup import setup
        await setup()                                                     # creates the local relational DB once
        self.state = self.READY
        self._ready.set()
        logger.info("Cognee runtime ready (llm=%s)", self.llm.model)

    def _run(self, coro_fn: Callable[[], Any]) -> "concurrent.futures.Future":
        self._ensure_thread()

        async def wrapped() -> Any:
            if self.state != self.READY:
                await self._load()
            return await coro_fn()
        return asyncio.run_coroutine_threadsafe(wrapped(), self._loop)

    def warm(self) -> None:
        """Start loading Cognee in the background (non-blocking)."""
        if self.state == self.IDLE:
            self._run(lambda: asyncio.sleep(0)).add_done_callback(self._note_failure)

    def _note_failure(self, fut: "concurrent.futures.Future") -> None:
        exc = fut.exception()
        if exc is not None:
            self.state, self.error = self.ERROR, f"{type(exc).__name__}: {exc}"[:300]
            logger.warning("Cognee runtime failed: %s", self.error)

    def status(self) -> Dict[str, Any]:
        return {"runtime": self.state, "error": self.error, "pending": self.pending,
                "llm": self.llm.model if self.llm else "", "storage": str(self.root), "docker": False}

    # --------------------------------------------------------------- operations
    async def _user(self) -> Any:
        if self._default_user is None:
            from cognee.modules.users.methods import get_default_user
            self._default_user = await get_default_user()
        return self._default_user

    def remember_async(self, user_id: str, text: str, *, memory_type: str, memory_id: str) -> bool:
        """Queue a memory for this user's graph. It is written to the durable outbox first and built in a batch
        shortly after. Returns False when Cognee is not usable or the memory is not worth an LLM pass."""
        if not self.available:
            return False
        if memory_type in self.SKIP_TYPES or len((text or "").strip()) < self.MIN_CHARS:
            return False
        if not self.outbox.add(user_id, text, memory_type, memory_id):
            return True                                   # identical text already queued: nothing more to do
        self.pending = self.outbox.count()
        self.events.publish(user_id, "remembering", memory_id=memory_id, memory_type=memory_type, text=text[:140])
        self._arm(user_id)
        return True

    def recover(self) -> None:
        """Re-queue everything left in the outbox (called after a restart)."""
        for uid in self.outbox.users():
            self._arm(uid)

    def _arm(self, user_id: str) -> None:
        """(Re)start the debounce timer for this user; a full batch flushes immediately."""
        self._ensure_thread()
        delay = 0.0 if self.outbox.count(user_id) >= self.MAX_BATCH else self.FLUSH_DELAY_S

        def arm() -> None:
            h = self._timers.pop(user_id, None)
            if h is not None:
                h.cancel()
            self._timers[user_id] = self._loop.call_later(
                delay, lambda: asyncio.ensure_future(self._flush(user_id)))
        self._loop.call_soon_threadsafe(arm)

    async def _flush(self, user_id: str) -> None:
        self._timers.pop(user_id, None)
        if self._flush_lock is None:
            self._flush_lock = asyncio.Lock()
        async with self._flush_lock:                       # one LLM-heavy build at a time across users
            rows = self.outbox.take(user_id, self.MAX_BATCH * 2)
            if not rows:
                return
            ids = [r[0] for r in rows]
            ds = dataset_for(user_id)
            try:
                if self.state != self.READY:
                    await self._load()
                user = await self._user()
                await self._cognee.add([r[1] for r in rows], dataset_name=ds,
                                       node_set=sorted({r[2] for r in rows}), user=user)
                await self._cognee.cognify(datasets=[ds], user=user)
            except Exception as exc:
                logger.warning("cognee batch failed (%d memories): %s", len(rows), exc)
                self.outbox.failed(ids)
                dead = [r[0] for r in rows if r[4] + 1 >= self.MAX_ATTEMPTS]
                if dead:
                    self.outbox.done(dead)
                    self.events.publish(user_id, "cognee_error", error=f"{type(exc).__name__}: {exc}"[:200])
                self.pending = self.outbox.count()
                if self.outbox.count(user_id):               # retry later with backoff
                    self._timers[user_id] = self._loop.call_later(
                        60.0 * (rows[0][4] + 1), lambda: asyncio.ensure_future(self._flush(user_id)))
                return
            self.outbox.done(ids)
            self.pending = self.outbox.count()
            self.events.publish(user_id, "graph_updated", memories=len(rows))
            if self.outbox.count(user_id):                   # more arrived while building
                self._arm(user_id)

    def recall(self, user_id: str, query: str, *, top_k: int = 8, timeout: float = 12.0) -> Optional[List[Any]]:
        """Cognee retrieval for one user. None when the runtime is not ready (caller falls back to local memory)."""
        if self.state != self.READY:
            if self.state == self.IDLE:
                self.warm()
            return None
        ds = dataset_for(user_id)

        async def job() -> List[Any]:
            return await self._cognee.recall(query, datasets=[ds], top_k=top_k, user=await self._user())

        try:
            return self._run(job).result(timeout=timeout)
        except Exception as exc:
            logger.debug("cognee recall failed: %s", exc)
            return None

    def graph(self, user_id: str, *, timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        """Nodes/edges of this user's Cognee graph, or None when there is none yet / runtime not ready."""
        if self.state != self.READY:
            if self.state == self.IDLE:
                self.warm()
            return None
        ds = dataset_for(user_id)

        async def job() -> Optional[Dict[str, Any]]:
            from cognee.modules.data.methods import get_datasets_by_name
            from cognee.modules.graph.methods import get_formatted_graph_data
            user = await self._user()
            found = await get_datasets_by_name([ds], user.id)
            if not found:
                return None
            return await get_formatted_graph_data(found[0].id, user)

        try:
            return self._run(job).result(timeout=timeout)
        except Exception as exc:
            logger.debug("cognee graph failed: %s", exc)
            return None

    def improve_async(self, user_id: str) -> bool:
        if not self.available:
            return False
        ds = dataset_for(user_id)

        async def job() -> None:
            await self._cognee.improve(dataset=ds)
            self.events.publish(user_id, "graph_updated", reason="improve")

        def done(f: "concurrent.futures.Future") -> None:
            if f.exception() is not None:
                logger.warning("cognee improve failed: %s", f.exception())
        self._run(job).add_done_callback(done)
        return True

    def forget_user(self, user_id: str) -> bool:
        """Drop one user's entire Cognee dataset (graph + vectors)."""
        if not self.available:
            return False
        ds = dataset_for(user_id)
        self.outbox.drop_user(user_id)
        self.pending = self.outbox.count()

        async def job() -> None:
            await self._cognee.forget(dataset=ds, user=await self._user())
            self.events.publish(user_id, "graph_updated", reason="forget")
        try:
            self._run(job).result(timeout=60)
            return True
        except Exception as exc:
            logger.debug("cognee forget failed: %s", exc)
            return False

    def shutdown(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
