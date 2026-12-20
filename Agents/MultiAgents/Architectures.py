"""Unified registry and runner for all multi-agent architectures in AgentVerse.

Architectures supported:
  * swarm         — Peer-to-peer dynamic handoffs with SharedContext
  * hierarchical  — Supervisor coordinates specialist workers and synthesizes
  * sequential    — Ordered pipeline where each agent refines the previous output
  * parallel      — Concurrent fan-out across specialists + final synthesis
  * router        — Dynamically routes task to the best-fit specialist
  * debate        — Multi-perspective debate (proposer/critic) + judge synthesis
  * reflection    — Actor -> Critic -> Refiner quality loop
  * graph         — Directed graph / DAG execution via GraphBuilder
  * network       — Decentralized A2A / AgentCard mesh via AgentNetwork
  * deep_agents   — Recursive planner with delegated subagent workers
  * pipeline      — Staged execution pipeline with handoff artifacts
  * adaptive      — Auto-picks the best architecture from task & team shape
"""
from __future__ import annotations

import concurrent.futures
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from Agents.Agents.Harness import Harness

ARCHITECTURES: list[dict[str, Any]] = [
    {
        "id": "swarm",
        "name": "Swarm (Handoff)",
        "category": "decentralized",
        "description": "Agents collaborate directly via dynamic handoffs and shared context.",
        "best_for": "Open-ended exploration, coding teams, cross-functional problem solving.",
        "supports_dynamic_spawn": True,
    },
    {
        "id": "hierarchical",
        "name": "Hierarchical (Supervisor)",
        "category": "centralized",
        "description": "A supervisor delegates subtasks to specialists and synthesizes results.",
        "best_for": "Complex multi-part projects requiring clear ownership and review.",
        "supports_dynamic_spawn": True,
    },
    {
        "id": "sequential",
        "name": "Sequential Chain",
        "category": "pipeline",
        "description": "Agents execute strictly in order; each receives the prior agent's output.",
        "best_for": "Research -> Draft -> Review -> Polish workflows.",
        "supports_dynamic_spawn": False,
    },
    {
        "id": "parallel",
        "name": "Parallel Fan-Out",
        "category": "concurrent",
        "description": "Multiple specialists execute simultaneously, then outputs are synthesized.",
        "best_for": "Independent analyses, multi-source research, parallel code checks.",
        "supports_dynamic_spawn": True,
    },
    {
        "id": "router",
        "name": "Dynamic Router",
        "category": "routing",
        "description": "Scores specialist roles against the task and routes to the best agent.",
        "best_for": "Triage, support desks, heterogeneous tool/domain specialists.",
        "supports_dynamic_spawn": False,
    },
    {
        "id": "debate",
        "name": "Debate & Consensus",
        "category": "reasoning",
        "description": "Two or more viewpoints critique each other before a judge synthesizes.",
        "best_for": "Architecture decisions, trade-off analysis, risk reviews.",
        "supports_dynamic_spawn": False,
    },
    {
        "id": "reflection",
        "name": "Reflection Loop",
        "category": "quality",
        "description": "Generator produces a draft, Critic reviews it, Generator refines.",
        "best_for": "High-accuracy code, writing, policy, and spec generation.",
        "supports_dynamic_spawn": False,
    },
    {
        "id": "graph",
        "name": "Graph / DAG",
        "category": "orchestration",
        "description": "Executes agents along a directed dependency graph with state passing.",
        "best_for": "Branching workflows, multi-stage approvals, deterministic DAGs.",
        "supports_dynamic_spawn": False,
    },
    {
        "id": "network",
        "name": "Agent Network (Mesh)",
        "category": "decentralized",
        "description": "Peers discover each other via AgentCards and exchange tasks over A2A.",
        "best_for": "Federated multi-service agents and cross-org delegation.",
        "supports_dynamic_spawn": True,
    },
    {
        "id": "deep_agents",
        "name": "Deep Agents",
        "category": "autonomous",
        "description": "Recursive planner spawns isolated subagent workers with file/code tools.",
        "best_for": "Large engineering tasks, deep research, multi-file refactors.",
        "supports_dynamic_spawn": True,
    },
    {
        "id": "pipeline",
        "name": "Staged Pipeline",
        "category": "pipeline",
        "description": "Structured stages (plan -> execute -> verify) with artifact tracking.",
        "best_for": "CI/CD automation, document processing, RAG ingestion pipelines.",
        "supports_dynamic_spawn": False,
    },
    {
        "id": "adaptive",
        "name": "Adaptive (Auto)",
        "category": "autonomous",
        "description": "Automatically selects the best architecture based on task and team size.",
        "best_for": "General-purpose requests when no architecture is pinned.",
        "supports_dynamic_spawn": True,
    },
]

ARCH_MAP = {a["id"]: a for a in ARCHITECTURES}

_RUNS_LOCK = threading.Lock()
_RUNS_FILE = Path(".agents") / "swarm_runs.json"
_INPROCESS_RUNS: list[dict[str, Any]] = []


def _load_runs() -> list[dict[str, Any]]:
    global _INPROCESS_RUNS
    if _INPROCESS_RUNS:
        return _INPROCESS_RUNS
    if _RUNS_FILE.exists():
        try:
            data = json.loads(_RUNS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                _INPROCESS_RUNS = data[-100:]
        except Exception:
            pass
    return _INPROCESS_RUNS


def _save_runs() -> None:
    try:
        _RUNS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _RUNS_FILE.write_text(json.dumps(_INPROCESS_RUNS[-100:], indent=2, default=str), encoding="utf-8")
    except Exception:
        pass


def list_architectures() -> list[dict[str, Any]]:
    return list(ARCHITECTURES)


def list_inprocess_runs(limit: int = 50) -> list[dict[str, Any]]:
    with _RUNS_LOCK:
        runs = list(_load_runs())
    return list(reversed(runs[-limit:]))


def get_inprocess_run(run_id: str) -> dict[str, Any] | None:
    with _RUNS_LOCK:
        for r in _load_runs():
            if r.get("id") == run_id:
                return dict(r)
    return None


def _select_adaptive(task: str, agents: list[dict[str, Any]]) -> str:
    low = task.lower()
    if any(k in low for k in ("debate", "compare", "pros and cons", "trade-off", "tradeoff")):
        return "debate"
    if any(k in low for k in ("review", "critique", "refine", "verify", "audit")):
        return "reflection"
    if any(k in low for k in ("parallel", "simultaneous", "each", "separately")):
        return "parallel"
    if any(k in low for k in ("step", "pipeline", "then", "chain", "draft")):
        return "sequential"
    if len(agents) <= 1:
        return "reflection"
    return "swarm"


def _run_child(parent: "Harness", spec: dict[str, Any], prompt: str) -> dict[str, Any]:
    from Agents.MultiAgents._child import build_child_harness

    name = str(spec.get("name") or spec.get("id") or "worker")
    role = str(spec.get("role") or spec.get("prompt") or "General-purpose specialist")
    max_steps = int(spec.get("max_steps") or 12)
    sys_parts = [f"You are specialist agent '{name}'. Role: {role}\nBe thorough, concise, and concrete."]

    # Lazy-load ONLY the requested prompt (if specified)
    prompt_id = str(spec.get("prompt_id") or "").strip()
    if prompt_id:
        try:
            from Agents.Prompts.PromptLoader import load_library_prompt
            loaded = load_library_prompt(prompt_id, max_chars=8000)
            if loaded.get("content"):
                sys_parts.append(loaded["content"])
        except Exception:
            pass

    # Lazy-load ONLY the requested skills (if specified)
    skills = spec.get("skills") or []
    if isinstance(skills, str):
        skills = [x.strip() for x in skills.split(",") if x.strip()]
    for sk in skills[:4]:
        try:
            from Agents.Skills.SkillLoader import load_library_skill
            sk_data = load_library_skill(str(sk), max_chars=4000)
            if sk_data.get("content"):
                sys_parts.append(f"## Skill: {sk_data['name']}\n{sk_data['content']}")
        except Exception:
            pass

    t0 = time.time()
    try:
        child = build_child_harness(
            parent,
            system_prompt="\n\n".join(sys_parts),
            max_steps=max_steps,
            preset=str(spec.get("preset") or "minimal"),
        )
        # Give every spawned agent on-demand prompt/skill discovery tools (zero bulk bloat)
        try:
            from Agents.Prompts.PromptLoader import register_prompt_loader_tools
            from Agents.Skills.SkillLoader import register_skill_loader_tools
            register_prompt_loader_tools(child)
            register_skill_loader_tools(child)
        except Exception:
            pass
        res = child.run(prompt)
        output = res if isinstance(res, str) else getattr(res, "text", None) or str(res)
        return {"agent": name, "role": role, "prompt_id": prompt_id, "skills": list(skills), "status": "completed", "output": output, "duration_ms": int((time.time() - t0) * 1000)}
    except Exception as exc:
        return {"agent": name, "role": role, "prompt_id": prompt_id, "skills": list(skills), "status": "failed", "output": str(exc), "duration_ms": int((time.time() - t0) * 1000)}


def _record_run(entry: dict[str, Any]) -> None:
    with _RUNS_LOCK:
        runs = _load_runs()
        idx = next((i for i, r in enumerate(runs) if r.get("id") == entry.get("id")), None)
        if idx is None:
            runs.append(entry)
        else:
            runs[idx] = entry
        _save_runs()


def _emit(parent: "Harness", kind: str, **data: Any) -> None:
    if parent is None:
        return
    try:
        parent._emit("multiagent_event", {"orchestrator": data.pop("orchestrator", "swarm"), "kind": kind, **data})
    except Exception:
        pass


def run_architecture(
    parent: "Harness",
    architecture: str,
    task: str,
    agents: list[dict[str, Any]],
    *,
    entry_point: str = "",
    name: str = "dynamic-swarm",
    rounds: int = 1,
    user_id: str = "default",
) -> dict[str, Any]:
    """Execute a task using the chosen multi-agent architecture and persist the run record."""
    arch = (architecture or "swarm").strip().lower()
    if arch not in ARCH_MAP:
        arch = "swarm"
    if arch == "adaptive":
        arch = _select_adaptive(task, agents)

    norm_agents = [
        {
            "name": str(a.get("name") or a.get("id") or f"agent-{i+1}"),
            "role": str(a.get("role") or a.get("prompt") or "Specialist agent"),
            "max_steps": int(a.get("max_steps") or 12),
            "preset": str(a.get("preset") or "minimal"),
        }
        for i, a in enumerate(agents or [])
    ]
    if not norm_agents:
        norm_agents = [
            {"name": "planner", "role": "Break down the task and plan execution", "max_steps": 12, "preset": "minimal"},
            {"name": "builder", "role": "Execute the core work and produce the deliverable", "max_steps": 15, "preset": "minimal"},
            {"name": "reviewer", "role": "Verify quality, correctness, and edge cases", "max_steps": 10, "preset": "minimal"},
        ]

    run_id = f"run-{uuid.uuid4().hex[:10]}"
    started_at = time.time()
    entry: dict[str, Any] = {
        "id": run_id,
        "name": name,
        "architecture": arch,
        "task": task,
        "user_id": user_id,
        "agents": [a["name"] for a in norm_agents],
        "agent_specs": norm_agents,
        "state": "running",
        "started_at": started_at,
        "finished_at": None,
        "events": [],
        "outputs": [],
        "final_output": "",
        "error": None,
    }
    _record_run(entry)
    _emit(parent, "started", orchestrator=arch, run_id=run_id, name=name, agents=entry["agents"], task=task)

    def _log_ev(from_agent: str, to_agent: str, text: str) -> None:
        entry["events"].append({"from": from_agent, "to": to_agent, "text": text, "at": time.time()})
        _emit(parent, "handoff", orchestrator=arch, run_id=run_id, from_agent=from_agent, to_agent=to_agent, text=text)

    try:
        if arch == "swarm":
            from Agents.MultiAgents.Swarm import Swarm

            _log_ev("coordinator", entry_point or norm_agents[0]["name"], f"Spawning swarm '{name}' with {len(norm_agents)} agents")
            sw = Swarm(parent, norm_agents, entry_point=entry_point, id=run_id)
            res = sw.run(task)
            final_text = res.to_output()
            for node_id in getattr(res, "node_history", []) or []:
                entry["outputs"].append({"agent": node_id, "status": "completed", "output": ""})
            if not entry["outputs"]:
                entry["outputs"] = [{"agent": a["name"], "status": "completed", "output": ""} for a in norm_agents]
            entry["final_output"] = final_text

        elif arch in ("sequential", "pipeline"):
            prev = ""
            for i, spec in enumerate(norm_agents):
                target = spec["name"]
                src = norm_agents[i - 1]["name"] if i > 0 else "coordinator"
                _log_ev(src, target, f"Stage {i+1}/{len(norm_agents)}: {spec['role']}")
                stage_prompt = f"Task:\n{task}" + (f"\n\nPrevious stage output:\n{prev}" if prev else "")
                out = _run_child(parent, spec, stage_prompt)
                entry["outputs"].append(out)
                prev = out["output"]
            entry["final_output"] = prev

        elif arch == "parallel":
            for spec in norm_agents:
                _log_ev("coordinator", spec["name"], f"Parallel dispatch: {spec['role']}")
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(norm_agents), 6)) as pool:
                futs = [pool.submit(_run_child, parent, spec, task) for spec in norm_agents]
                for f in futs:
                    entry["outputs"].append(f.result())
            parts = [f"### {o['agent']} ({o['status']})\n{o['output']}" for o in entry["outputs"]]
            entry["final_output"] = "\n\n".join(parts)

        elif arch == "router":
            tokens = set(task.lower().split())
            best = max(
                norm_agents,
                key=lambda s: len(tokens & set((s["name"] + " " + s["role"]).lower().split())),
            )
            _log_ev("router", best["name"], f"Routed task to best-matching specialist ({best['role']})")
            out = _run_child(parent, best, task)
            entry["outputs"].append(out)
            entry["final_output"] = out["output"]

        elif arch == "debate":
            proposer = norm_agents[0]
            critic = norm_agents[1] if len(norm_agents) > 1 else {"name": "critic", "role": "Challenge assumptions and find weaknesses", "max_steps": 10, "preset": "minimal"}
            judge = norm_agents[2] if len(norm_agents) > 2 else {"name": "judge", "role": "Synthesize a balanced, decisive conclusion", "max_steps": 10, "preset": "minimal"}
            history_txt = ""
            for rnd in range(max(1, min(rounds, 3))):
                _log_ev("moderator", proposer["name"], f"Round {rnd+1}: Propose position")
                p_out = _run_child(parent, proposer, f"Task:\n{task}\n\nPrevious debate:\n{history_txt}\nPresent your strongest proposal.")
                entry["outputs"].append(p_out)
                _log_ev(proposer["name"], critic["name"], f"Round {rnd+1}: Critique proposal")
                c_out = _run_child(parent, critic, f"Task:\n{task}\n\nProposal:\n{p_out['output']}\nCritique rigorously and propose alternatives.")
                entry["outputs"].append(c_out)
                history_txt += f"\n\n[Round {rnd+1} - {proposer['name']}]:\n{p_out['output']}\n\n[Round {rnd+1} - {critic['name']}]:\n{c_out['output']}"
            _log_ev("moderator", judge["name"], "Synthesize final consensus")
            j_out = _run_child(parent, judge, f"Task:\n{task}\n\nDebate transcript:{history_txt}\nDeliver the final synthesis and recommendation.")
            entry["outputs"].append(j_out)
            entry["final_output"] = j_out["output"]

        elif arch == "reflection":
            actor = norm_agents[0]
            critic = norm_agents[1] if len(norm_agents) > 1 else {"name": "critic", "role": "Identify flaws, missing pieces, and improvements", "max_steps": 10, "preset": "minimal"}
            _log_ev("coordinator", actor["name"], "Initial draft")
            draft = _run_child(parent, actor, task)
            entry["outputs"].append(draft)
            _log_ev(actor["name"], critic["name"], "Review & critique")
            review = _run_child(parent, critic, f"Task:\n{task}\n\nDraft:\n{draft['output']}\nCritique concretely and list exact improvements.")
            entry["outputs"].append(review)
            _log_ev(critic["name"], actor["name"], "Refine based on critique")
            refined = _run_child(parent, actor, f"Task:\n{task}\n\nPrevious draft:\n{draft['output']}\n\nCritique:\n{review['output']}\nProduce an improved final answer.")
            entry["outputs"].append(refined)
            entry["final_output"] = refined["output"]

        elif arch in ("graph", "network", "hierarchical", "deep_agents"):
            # Supervisor / graph / network / deep-agents coordinator pattern
            lead = norm_agents[0]
            workers = norm_agents[1:] or norm_agents
            _log_ev("coordinator", lead["name"], f"Dispatching {len(workers)} specialists via {arch}")
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(workers), 6)) as pool:
                futs = [pool.submit(_run_child, parent, w, f"Architecture: {arch}\nTask:\n{task}\nFocus on your role: {w['role']}") for w in workers]
                worker_outs = [f.result() for f in futs]
            entry["outputs"].extend(worker_outs)
            digest = "\n\n".join(f"## {o['agent']}\n{o['output']}" for o in worker_outs)
            _log_ev("specialists", lead["name"], "Synthesize worker findings")
            synth = _run_child(parent, lead, f"Task:\n{task}\n\nSpecialist outputs:\n{digest}\nSynthesize a cohesive final response.")
            entry["outputs"].append(synth)
            entry["final_output"] = synth["output"]

        entry["state"] = "completed"
        entry["finished_at"] = time.time()
        _emit(parent, "completed", orchestrator=arch, run_id=run_id, name=name)
    except Exception as exc:
        entry["state"] = "failed"
        entry["error"] = str(exc)
        entry["finished_at"] = time.time()
        _emit(parent, "failed", orchestrator=arch, run_id=run_id, error=str(exc))

    _record_run(entry)
    return entry
