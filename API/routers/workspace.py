from __future__ import annotations

from typing import TYPE_CHECKING, Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

if TYPE_CHECKING:
    from Agents.facade import AgentVerse

from API.deps import _BUILT_AGENTS, _load_user_threads, _resolve_user_id, _save_user_threads, _user_store_dir


def user_workspace_router() -> APIRouter:
    import shutil

    r = APIRouter(prefix="/v1", tags=["user-workspace"])

    @r.get("/threads")
    async def get_threads(request: Request):
        uid = _resolve_user_id(request)
        return {"user_id": uid, "threads": _load_user_threads(uid)}

    @r.put("/threads")
    async def save_threads(body: dict[str, Any], request: Request):
        uid = _resolve_user_id(request)
        threads = body.get("threads")
        if not isinstance(threads, list):
            threads = []
        _save_user_threads(uid, threads)
        return {"saved": True, "count": len(threads)}

    @r.delete("/threads/{thread_id}")
    async def delete_thread(thread_id: str, request: Request):
        uid = _resolve_user_id(request)
        threads = [t for t in _load_user_threads(uid) if t.get("id") != thread_id]
        _save_user_threads(uid, threads)
        return {"deleted": thread_id}

    @r.get("/memory")
    async def get_memory(request: Request):
        uid = _resolve_user_id(request)
        mem_dir = _user_store_dir(uid) / "memory"
        files = []
        if mem_dir.exists():
            for f in sorted(mem_dir.rglob("*")):
                if f.is_file():
                    files.append({"name": str(f.relative_to(mem_dir)), "size": f.stat().st_size})
        threads = _load_user_threads(uid)
        return {
            "user_id": uid,
            "session_id": f"user-{uid}",
            "memory_path": str(mem_dir),
            "files": files,
            "thread_count": len(threads),
        }

    @r.delete("/memory")
    async def clear_memory(request: Request):
        uid = _resolve_user_id(request)
        mem_dir = _user_store_dir(uid) / "memory"
        if mem_dir.exists():
            shutil.rmtree(mem_dir, ignore_errors=True)
        for k in [k for k in list(_BUILT_AGENTS.keys()) if k.endswith(f":{uid}")]:
            _BUILT_AGENTS.pop(k, None)
        return {"cleared": True, "user_id": uid}

    @r.get("/suggestions")
    async def get_suggestions(request: Request):
        """Generate dynamic, general-purpose prompt suggestions from user memory, threads, agents, and workflows."""
        from API.deps import _load_active_config_dict
        from Agents.SelfImproving.factory import list_custom_agents

        uid = _resolve_user_id(request)
        threads = _load_user_threads(uid)
        cfg = _load_active_config_dict()
        custom_agents = list_custom_agents(user_id=uid)
        mem_dir = _user_store_dir(uid) / "memory"
        mem_files = [f.name for f in mem_dir.rglob("*") if f.is_file()] if mem_dir.exists() else []

        suggestions: list[dict[str, str]] = []
        source = "general"

        # 1. Context from most recent thread
        if threads:
            latest = sorted(threads, key=lambda t: t.get("updatedAt") or t.get("createdAt") or 0, reverse=True)[0]
            title = str(latest.get("title") or "").strip()
            if title and title.lower() not in ("new thread", "default thread"):
                source = "memory"
                suggestions.append({
                    "label": f"Continue: {title[:42]}",
                    "text": f"Continue our previous work on \"{title}\". Review what was done so far, identify the next highest-impact step, and execute it.",
                    "source": "thread",
                })

        # 2. Context from user memory / RAG documents
        if mem_files:
            source = "memory"
            suggestions.append({
                "label": "Use saved memory & context",
                "text": "Review my saved memory and context files, summarize what you currently remember about my ongoing work, and propose next steps.",
                "source": "memory",
            })

        # 3. Context from self-created custom agents
        if custom_agents:
            a = custom_agents[-1]
            suggestions.append({
                "label": f"Run {a['name']} swarm",
                "text": f"Spawn a dynamic swarm using my custom agent '{a['name']}' ({a['role']}) with the {a.get('architecture', 'adaptive')} architecture and propose how to improve it.",
                "source": "agent",
            })

        # 4. General-purpose fallbacks tailored to active capabilities
        wf_ids = list((cfg.get("workflows") or {}).get("ids") or [])
        fallbacks = [
            {
                "label": "Spawn a dynamic agent team",
                "text": "Design a multi-agent team for my current goal, create any missing specialist agents, and run them with the best architecture (swarm, parallel, debate, or sequential).",
                "source": "swarm",
            },
            {
                "label": "Create a custom specialist agent",
                "text": "Create a reusable specialist agent tailored to what I'm working on right now, bind the right tools and workflow, and explain how to improve it over time.",
                "source": "builder",
            },
            {
                "label": wf_ids[0].replace("-", " ").title() if wf_ids else "Inspect workspace & plan",
                "text": f"Use my available tools and workflows ({', '.join(wf_ids[:3]) if wf_ids else 'files, shell, web, memory'}) to inspect the current workspace and propose a concrete action plan.",
                "source": "workflow",
            },
        ]
        for fb in fallbacks:
            if len(suggestions) >= 3:
                break
            suggestions.append(fb)

        return {"suggestions": suggestions[:3], "source": source, "memory_files": len(mem_files), "threads": len(threads)}

    return r
