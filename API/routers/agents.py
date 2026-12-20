from __future__ import annotations

from typing import TYPE_CHECKING, Any, AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

if TYPE_CHECKING:
    from Agents.facade import AgentVerse

from API import schemas
from API.deps import _BUILT_AGENTS, _av, _execution_prompt, _get_or_build_agent, _load_active_config_dict, _resolve_user_id


def agents_router() -> APIRouter:
    import asyncio
    import json
    import threading
    import uuid
    from fastapi import HTTPException

    r = APIRouter(prefix="/v1/agents", tags=["agents"])

    @r.get("")
    async def list_agents():
        cfg = _load_active_config_dict()
        default_name = cfg.get("name") or "support-copilot"
        items = [
            {
                "id": name,
                "name": inst.config.name,
                "patterns": inst.pattern_names,
                "subagents": list(inst.roster),
                "harness_started": inst.harness is not None,
            }
            for name, inst in _BUILT_AGENTS.items()
        ]
        if not any(i["id"] == default_name for i in items):
            items.insert(
                0,
                {
                    "id": default_name,
                    "name": default_name,
                    "patterns": (cfg.get("patterns") or {}).get("names") or [],
                    "subagents": [s.get("id") for s in (cfg.get("subagents") or []) if isinstance(s, dict)],
                    "harness_started": False,
                },
            )
        return {"agents": items, "active": default_name}

    @r.get("/{agent_id}")
    async def get_agent(agent_id: str):
        inst = _BUILT_AGENTS.get(agent_id)
        if inst is None:
            cfg = _load_active_config_dict()
            return {
                "id": agent_id,
                "name": cfg.get("name") or agent_id,
                "config": cfg,
                "harness_started": False,
            }
        return {
            "id": agent_id,
            "name": inst.config.name,
            "workspace": str(inst.workspace),
            "patterns": inst.pattern_names,
            "subagents": list(inst.roster),
            "harness_started": inst.harness is not None,
        }

    @r.post("/{agent_id}/warmup")
    async def warmup_agent(agent_id: str, request: Request):
        uid = _resolve_user_id(request)
        inst = await asyncio.to_thread(_get_or_build_agent, agent_id, uid)
        return {
            "ready": inst.harness is not None,
            "id": agent_id,
            "user_id": uid,
            "name": inst.config.name,
            "patterns": inst.pattern_names,
            "subagents": list(inst.roster),
        }

    @r.post("/{agent_id}/run")
    async def run_agent(agent_id: str, body: schemas.RunAgentRequest, request: Request):
        prompt = body.input if isinstance(body.input, str) else json.dumps(body.input)
        if not prompt.strip():
            raise HTTPException(status_code=400, detail="Input prompt is required.")
        uid = _resolve_user_id(request)
        inst = _BUILT_AGENTS.get(f"{agent_id}:{uid}") or _BUILT_AGENTS.get(agent_id)
        if inst is None or inst.harness is None:
            inst = await asyncio.to_thread(_get_or_build_agent, agent_id, uid)
        if inst.harness is None:
            raise HTTPException(status_code=500, detail="Agent harness failed to initialize.")

        captured: list[dict[str, Any]] = []

        def _on_event(ev):
            captured.append({"type": ev.type, "step": ev.step, "data": ev.data or {}})

        unsub = inst.event_log.subscribe(_on_event) if inst.event_log is not None else None
        try:
            result = await asyncio.to_thread(inst.harness.run, prompt)
        finally:
            if callable(unsub):
                unsub()

        final_text = ""
        status = "completed"
        steps = 0
        for ev in reversed(captured):
            if ev["type"] == "Final":
                final_text = str((ev["data"] or {}).get("text") or "")
                status = str((ev["data"] or {}).get("status") or "completed")
                steps = int((ev["data"] or {}).get("steps") or 0)
                break
            if ev["type"] == "ModelResponse" and not final_text:
                final_text = str((ev["data"] or {}).get("text") or "")
        if not final_text and isinstance(result, str):
            final_text = result
        elif not final_text and hasattr(result, "text"):
            final_text = str(getattr(result, "text") or "")

        return {
            "run_id": str(uuid.uuid4()),
            "agent_id": agent_id,
            "status": status,
            "output": final_text,
            "iterations": steps,
            "events": captured,
        }

    @r.post("/{agent_id}/run/stream")
    async def stream_agent(agent_id: str, body: schemas.RunAgentRequest, request: Request) -> StreamingResponse:
        """SSE stream of AgentEvents."""
        prompt = body.input if isinstance(body.input, str) else json.dumps(body.input)
        if not prompt.strip():
            raise HTTPException(status_code=400, detail="Input prompt is required.")
        uid = _resolve_user_id(request)

        async def events() -> AsyncIterator[str]:
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

            def _emit(payload: dict[str, Any] | None) -> None:
                try:
                    loop.call_soon_threadsafe(queue.put_nowait, payload)
                except RuntimeError:
                    # The client may disconnect while the harness is still unwinding.
                    pass

            _emit({"type": "status", "data": {"message": "Building agent..."}})
            try:
                inst = _BUILT_AGENTS.get(f"{agent_id}:{uid}") or _BUILT_AGENTS.get(agent_id)
                if inst is None or inst.harness is None:
                    inst = await asyncio.to_thread(_get_or_build_agent, agent_id, uid)
            except Exception as exc:
                _emit({"type": "error", "data": {"message": str(exc)}})
                _emit(None)
                return

            if inst.harness is None:
                _emit({"type": "error", "data": {"message": "Agent harness failed to initialize."}})
                _emit(None)
                return
            available_tools = set(getattr(inst.harness.tools, "names", ()) or ())
            team_swarm = (inst.swarm or {}) if (inst.swarm or {}).get("mode") == "in_process" else {}
            delegation_available = bool(
                (getattr(inst.harness.config, "allow_delegate", False)
                 and {"run_deep_agents", "delegate"} & available_tools)
                or (team_swarm and team_swarm.get("tool") in available_tools)
            )
            run_prompt = _execution_prompt(
                prompt, body.mode, delegation_available,
                team_agents=[a.get("name") for a in team_swarm.get("agents") or []],
                can_plan="update_plan" in available_tools,
            )
            _emit({
                "type": "execution_mode",
                "data": {
                    "mode": body.mode,
                    "delegation_available": delegation_available,
                    "team_agents": team_swarm.get("agents") or [],
                },
            })

            def _on_event(ev):
                # MultiAgent log entries only carry scalar fields; the full payload
                # (with plan nodes) is forwarded by _on_harness_event below.
                if ev.type == "MultiAgent":
                    return
                _emit({"type": ev.type, "step": ev.step, "data": ev.data or {}})

            def _on_harness_event(event_type: str, data: Any) -> None:
                payload = data if isinstance(data, dict) else {"value": data}
                if event_type == "checklist_update":
                    _emit({"type": "plan", "data": payload})
                elif event_type == "multiagent_event":
                    _emit({"type": "MultiAgent", "data": payload})
                elif event_type == "subagent_event":
                    _emit({"type": "subagent_event", "data": payload})

            unsub = inst.event_log.subscribe(_on_event) if inst.event_log is not None else None

            def _worker():
                previous_emitter = getattr(inst.harness.config, "event_emitter", None)

                def _chained(event_type: str, data: Any) -> None:
                    _on_harness_event(event_type, data)
                    if callable(previous_emitter):
                        try:
                            previous_emitter(event_type, data)
                        except Exception:
                            pass

                inst.harness.config.event_emitter = _chained
                try:
                    from Agents.LLM.Model import (
                        current_model_stream_source,
                        model_stream_callback,
                    )

                    def _on_model_chunk(kind: str, chunk: str) -> None:
                        if not chunk:
                            return
                        source = current_model_stream_source()
                        agent = {"agent": source} if source else {}
                        if kind == "reasoning":
                            _emit({"type": "reasoning", "data": {"text": chunk, **agent}})
                        elif kind == "content":
                            _emit({
                                "type": "subagent_chunk" if source else "message_chunk",
                                "data": {"text": chunk, **agent},
                            })

                    with model_stream_callback(_on_model_chunk):
                        inst.harness.run(run_prompt)
                except Exception as exc:
                    _emit({"type": "error", "data": {"message": str(exc)}})
                finally:
                    inst.harness.config.event_emitter = previous_emitter
                    if callable(unsub):
                        try:
                            unsub()
                        except Exception:
                            pass
                    _emit({"type": "done", "data": {}})
                    _emit(None)

            threading.Thread(target=_worker, daemon=True).start()

            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item, default=str)}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return r


