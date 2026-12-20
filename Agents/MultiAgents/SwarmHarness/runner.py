"""run_swarm — the harness entry point the supervisor spawns per run.

Reads the frozen swarm.json, wires prices + PostOffice, runs to quiescence,
and writes the final events (incl. project diff for `write: [project]`).
"""
import asyncio
import json
import os
import signal

from .agents import prices
from .home import RUNS
from .launch import manifest
from .postoffice import PostOffice
from .sandbox import SANDBOXED
from .store import log, open_db


async def run_swarm(run_id):
    run = RUNS / run_id
    swarm = json.loads((run / "swarm.json").read_text())
    db = open_db(run_id)
    (run / "harness.pid").write_text(str(os.getpid()))
    log(db, None, "run_start", name=swarm["name"], goal=swarm["goal"],
        agents=[a["id"] for a in swarm["agents"]])

    price_list = prices({a["model"] for a in swarm["agents"] if a.get("adapter") not in SANDBOXED})
    log(db, None, "prices", models=price_list)
    office = PostOffice(run, swarm, db, price_list)
    main = asyncio.create_task(office.run())
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, main.cancel)
    stopped = False
    try:
        await main
    except asyncio.CancelledError:
        stopped = True
    await office.close()
    for agent in office.agents.values():  # anything still alive after a stop
        if getattr(agent, "proc", None) and agent.proc.returncode is None:
            agent.proc.kill()
    spent = sum(a.cost for a in office.agents.values())
    if (run / "project.json").exists():  # what the swarm changed in the user's folder
        before = json.loads((run / "project.json").read_text())
        after = manifest(Path(before["path"]))
        old = before["before"]
        log(db, None, "project_changes", path=before["path"],
            added=sorted(set(after) - set(old)), deleted=sorted(set(old) - set(after)),
            modified=sorted(f for f in set(old) & set(after) if old[f] != after[f]))
    outcome = "stopped" if stopped else "out of budget" if office.halted else "quiescent"
    log(db, None, "run_done", stopped=stopped, outcome=outcome,
        tokens=sum(a.tokens for a in office.agents.values()), cost=round(spent, 6))
