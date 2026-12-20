from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from API.deps import _resolve_user_id, _user_store_dir

_LOCK = threading.Lock()
_RAG_RUNS_FILE = Path(".agents") / "rag_pipelines.json"


def _read_runs() -> list[dict[str, Any]]:
    if not _RAG_RUNS_FILE.exists():
        return []
    try:
        data = json.loads(_RAG_RUNS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_runs(items: list[dict[str, Any]]) -> None:
    _RAG_RUNS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _RAG_RUNS_FILE.write_text(json.dumps(items[-100:], indent=2, default=str), encoding="utf-8")


def rag_router() -> APIRouter:
    r = APIRouter(prefix="/v1/rag", tags=["rag"])

    @r.get("/pipelines")
    async def list_pipelines(request: Request):
        uid = _resolve_user_id(request)
        mem_dir = _user_store_dir(uid) / "memory"
        docs = []
        if mem_dir.exists():
            for f in sorted(mem_dir.rglob("*")):
                if f.is_file():
                    docs.append({"name": str(f.relative_to(mem_dir)), "size": f.stat().st_size, "updated_at": f.stat().st_mtime})
        with _LOCK:
            runs = list(reversed(_read_runs()[-30:]))
        return {"documents": docs, "runs": runs, "backend": "local-vector"}

    @r.post("/ingest")
    async def ingest(body: dict[str, Any], request: Request):
        uid = _resolve_user_id(request)
        title = str(body.get("title") or body.get("name") or f"doc-{uuid.uuid4().hex[:6]}").strip()
        content = str(body.get("content") or body.get("text") or "").strip()
        if not content:
            raise HTTPException(status_code=400, detail="content is required.")
        rag_dir = _user_store_dir(uid) / "memory" / "rag"
        rag_dir.mkdir(parents=True, exist_ok=True)
        slug = "".join(c if c.isalnum() or c in ("-", "_", ".") else "-" for c in title).strip("-") or f"doc-{uuid.uuid4().hex[:6]}"
        target = rag_dir / (slug if slug.endswith((".md", ".txt")) else f"{slug}.md")
        target.write_text(content, encoding="utf-8")
        run = {
            "id": f"rag-{uuid.uuid4().hex[:8]}",
            "title": title,
            "path": str(target),
            "bytes": len(content.encode("utf-8")),
            "chunks": max(1, (len(content) + 799) // 800),
            "state": "completed",
            "user_id": uid,
            "created_at": time.time(),
        }
        with _LOCK:
            runs = _read_runs()
            runs.append(run)
            _write_runs(runs)
        return {"ingested": True, "pipeline": run}

    @r.post("/query")
    async def query(body: dict[str, Any], request: Request):
        q = str(body.get("query") or "").strip().lower()
        if not q:
            return {"matches": []}
        uid = _resolve_user_id(request)
        rag_dir = _user_store_dir(uid) / "memory"
        matches: list[dict[str, Any]] = []
        if rag_dir.exists():
            terms = [t for t in q.split() if len(t) > 1]
            for f in rag_dir.rglob("*"):
                if not f.is_file() or f.suffix.lower() not in (".md", ".txt", ".json"):
                    continue
                try:
                    txt = f.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    continue
                low = txt.lower()
                score = sum(low.count(t) for t in terms)
                if score > 0:
                    matches.append({"file": str(f.relative_to(rag_dir)), "score": score, "snippet": txt[:500]})
        matches.sort(key=lambda m: m["score"], reverse=True)
        return {"query": q, "matches": matches[:10]}

    return r
