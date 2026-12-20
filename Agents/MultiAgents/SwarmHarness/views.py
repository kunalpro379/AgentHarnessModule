"""Read-only views over events.db: watch, ls, wait, summary, show.

Every view only reads the run folder; the harness is the only writer.
"""
import json
import sqlite3
import sys
import time

from .home import RUNS
from .supervisor import supervisor_url


COLORS = [36, 33, 35, 32, 34, 91, 96, 93]


def events_after(db, last, agent=None):
    query = "select id, agent, type, data from events where id > ?"
    args = [last]
    if agent:
        query += " and (agent = ? or agent is null)"
        args.append(agent)
    return db.execute(query + " order by id", args).fetchall()


def watch(run_id, agent=None):
    """Print the run's events as they arrive. Ends when the run does."""
    path = RUNS / run_id / "events.db"
    if not (RUNS / run_id).exists():
        sys.exit(f"no run named {run_id}")
    if not path.exists():
        print("waiting for the supervisor to start it (is one running? `agentverse-swarm up`)")
    while not path.exists():
        time.sleep(0.5)

    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    color, last, blank = {}, 0, {}
    while True:
        for event_id, who, type_, data in events_after(db, last, agent):
            last = event_id
            data = json.loads(data)
            if type_ == "run_start":
                for i, name in enumerate(data["agents"]):
                    color[name] = COLORS[i % len(COLORS)]
            line = describe(type_, data)
            if line is None:
                continue
            if type_ == "text" and not line.strip() and blank.get(who, True):
                continue  # no runs of empty lines, and none right after a tool call
            blank[who] = type_ != "text" or not line.strip()
            tag = f"\033[1;{color.get(who, 37)}m[{who or 'harness'}]\033[0m"
            for part in line.split("\n"):
                print(f"{tag} {part}", flush=True)
            if type_ == "run_done":
                return
        time.sleep(0.3)


def describe(type_, data):
    """One event as text for a terminal. None: not worth a line."""
    if type_ == "run_start":
        return f"{data['name']}: {len(data['agents'])} agents · {data['goal']}"
    if type_ == "agent_start":
        return f"\033[2mstarted · {data['model']}\033[0m"
    if type_ == "text":
        return data["text"]
    if type_ == "tool_call":
        return f"\033[2m→ {data['title']}\033[0m"
    if type_ == "tool_result" and data["status"] == "failed":
        return f"\033[31m✗ {data['output'].splitlines()[0] if data['output'] else 'failed'}\033[0m"
    if type_ == "permission":
        return f"\033[33m? {data['title']} → {data['decision']}\033[0m"
    if type_ == "message":
        to = f"→ {data['to']}" + (f" (re [{data['in_reply_to']}])" if data.get("in_reply_to") else "")
        ask = " · expects a reply" if data.get("expect_reply") else "" if data.get("wake", True) else " · note (no wake)"
        return f"\033[1;36m✉ [{data['msg']}] {to}{ask}\033[0m\n" + "\n".join("  │ " + t for t in data["text"].splitlines())
    if type_ == "message_rejected":
        return f"\033[31m✉ rejected (to {data.get('to')}): {data['reason']}\033[0m"
    if type_ == "completion" and data["how"] != "reply":
        return f"\033[33m· [{data['request']}] {data['how']}: {data['why']}\033[0m"
    if type_ == "turn_start" and data["turn"] > 1:
        woke = ", ".join(f"[{m}]" for m in data["messages"]) or "a notice"
        return f"\033[1m⏰ woken by {woke} (turn {data['turn']})\033[0m"
    if type_ == "agent_spawned":
        return (f"\033[1m✚ created {data['child']}\033[0m from template {data['template']} · {data['budget']:,} tokens "
                f"(taken from its own: {data['parent_budget']:,} left)")
    if type_ == "spawn_refused":
        return f"\033[31m✚ spawn refused ({data['name'] or '?'}): {data['reason']}\033[0m"
    if type_ == "swarm_budget_warning":
        return f"\033[33m⚠ the swarm has used 80% of its budget ({data['tokens']:,} of {data['budget']:,} tokens)\033[0m"
    if type_ == "swarm_budget_exhausted":
        return f"\033[31m■ the swarm is out of budget ({data['tokens']:,} of {data['budget']:,} tokens) - stopping everyone\033[0m"
    if type_ == "budget_warning":
        return f"\033[33m⚠ 80% of budget ({data['tokens']:,} of {data['budget']:,} tokens)\033[0m"
    if type_ == "budget_exhausted":
        return f"\033[31m■ out of budget ({data['tokens']:,} of {data['budget']:,} tokens) - stopped\033[0m"
    if type_ == "turn_end":
        return f"\033[2m… ended turn {data['turn']} · {data['tokens'] or 0:,} tokens · sleeping\033[0m"
    if type_ == "agent_done":
        return f"\033[1mdone ({data['stop']}) · {data.get('turns', 1)} turns · {data['tokens'] or 0:,} tokens\033[0m"
    if type_ == "agent_error":
        return f"\033[31merror: {data['error']}\033[0m"
    if type_ == "project_changes":
        n = len(data["added"]) + len(data["modified"]) + len(data["deleted"])
        return f"\033[1m{n} files changed in {data['path']}\033[0m" + "".join(
            f"\n  {m} {f}" for m, key in (("+", "added"), ("~", "modified"), ("-", "deleted")) for f in data[key])
    if type_ == "run_done":
        spent = f" · {data.get('tokens', 0):,} tokens · ${data['cost']:.3f}" if data.get("cost") else ""
        outcome = data.get("outcome") or ("stopped" if data["stopped"] else "quiescent")
        return {"stopped": "stopped", "out of budget": "out of budget: everyone stopped"}.get(
            outcome, "quiescent: nobody working, no mail left") + spent
    return None


def status(run_id):
    path = RUNS / run_id / "events.db"
    if not path.exists():
        return "waiting"
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    types = [t for (t,) in db.execute("select type from events")]
    if "run_done" in types:
        return "finished"
    done = types.count("agent_done") + types.count("agent_error")
    return f"running ({done}/{types.count('agent_start')} agents done)"


def ls():
    for run in sorted(RUNS.glob("*/"), key=lambda p: p.stat().st_mtime):
        print(f"{run.name:40} {status(run.name)}")


def summary(run_id):
    """What happened in a run, for a person or an agent: state, outcome, each agent, cost, last words."""
    run = RUNS / run_id
    out = {"id": run_id, "state": "waiting", "url": f"{supervisor_url()}/#/run/{run_id}" if supervisor_url() else None}
    path = run / "events.db"
    if not path.exists():
        return out
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    agents, last_words, errors = {}, {}, []
    out["state"] = "running"
    for who, type_, data in db.execute("select agent, type, data from events order by id"):
        data = json.loads(data)
        if type_ == "agent_start":
            agents.setdefault(who, {"id": who, "state": "working"})
        elif type_ == "turn_start":
            last_words[who] = []
        elif type_ == "text" and who:
            last_words.setdefault(who, []).append(data["text"])
        elif type_ == "agent_done":
            agents.setdefault(who, {"id": who}).update(state="done", stop=data["stop"], tokens=data.get("tokens"),
                                                       cost=data.get("cost"))
        elif type_ == "agent_error":
            agents.setdefault(who, {"id": who}).update(state="failed", error=data["error"])
            errors.append(who)
        elif type_ == "project_changes":
            out["project"] = data
        elif type_ == "run_done":
            out.update(state="finished", outcome=data.get("outcome") or ("stopped" if data["stopped"] else "quiescent"),
                       tokens=data.get("tokens"), cost=data.get("cost"))
    if out["state"] == "finished" and errors and out["outcome"] == "quiescent":
        out["outcome"] = "finished with errors"
    for agent in agents.values():
        words = "\n".join(last_words.get(agent["id"], [])).strip()
        agent["last_words"] = words[-1500:]
    out["agents"] = list(agents.values())
    return out


def wait(run_id, timeout=240):
    """Block until the run finishes or timeout seconds pass (0: just look). Returns (exit code, summary).

    0 finished cleanly · 1 finished badly (stopped, out of budget, an agent failed) · 2 no such run ·
    124 still running: call again."""
    if not (RUNS / run_id).is_dir() or "/" in run_id:
        return 2, {"id": run_id, "state": "unknown", "error": f"no run named {run_id}"}
    deadline = time.time() + timeout
    while True:
        info = summary(run_id)
        if info["state"] == "finished":
            return (0 if info["outcome"] == "quiescent" else 1), info
        if time.time() >= deadline:
            return 124, info
        time.sleep(1)


def show(info):
    """A summary, for people."""
    lines = [f"{info['id']}: {info['state']}" + (f" ({info['outcome']})" if info.get("outcome") else "")]
    if info.get("cost") is not None:
        lines[0] += f" · {info.get('tokens') or 0:,} tokens · ${info['cost']:.3f}"
    for agent in info.get("agents", []):
        how = agent.get("stop") or agent.get("error") or agent["state"]
        lines.append(f"  {agent['id']}: {how}")
        if info["state"] == "finished" and agent.get("last_words"):
            lines += ["    │ " + line for line in agent["last_words"].splitlines()[-12:]]
    changes = info.get("project")
    if changes:
        changed = [("+", f) for f in changes["added"]] + [("~", f) for f in changes["modified"]] + \
                  [("-", f) for f in changes["deleted"]]
        lines.append(f"  changed in {changes['path']}:" if changed else f"  nothing changed in {changes['path']}")
        lines += [f"    {mark} {f}" for mark, f in changed]
    if info.get("url"):
        lines.append(f"  {info['url']}")
    return "\n".join(lines)
