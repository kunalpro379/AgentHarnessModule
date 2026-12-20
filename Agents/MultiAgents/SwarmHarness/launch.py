"""Launch a swarm: validate the file, freeze prompts, drop a request.

The supervisor (outside any sandbox) picks the request up and starts the harness.
If none is running, one is started in the background.
"""
import json
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import providers
from .config import PROJECT, Caps, grants, load, starters, total_budget
from .home import HOME, RUNS, REQUESTS
from .sandbox import SANDBOXED, adapter as adapter_of, wrap as sandbox_wrap
from .supervisor import ensure_supervisor
from .validate import validate


def launch(path, caps=None, text=None, project=None):
    """Validate a swarm file, ask the supervisor to start it, return its ID.

    text: the file's contents (e.g. from stdin); then path is only a label, and
    prompts must be inline. project: the user's folder that agents with
    `write: [project]` edit directly (their working directory). Starts a
    supervisor if none is running."""
    path = Path(path)
    caps = caps or Caps()
    text = path.read_text() if text is None else text
    config = load(path, text)
    problems = validate(config, caps, base=path.parent if path.is_file() else None) + providers.problems(config)
    project = Path(project).resolve() if project else None
    writers = [i for i, g in grants(config).items() if PROJECT in g["write"]]
    writers += [t.id for t in config.templates if any(
        PROJECT in (config.policies or {}).get(p).write for p in t.policies or [] if (config.policies or {}).get(p))]
    if project and not project.is_dir():
        problems.append(f"--project {project}: no such folder")
    elif project and project.is_relative_to(HOME):
        problems.append(f"--project {project}: that's inside {HOME}")
    if writers and not project:
        problems.append(f"{', '.join(writers)} may write the project, but no --project was given")
    if problems:
        raise ValueError("\n".join(problems))

    run_id = f"{config.name}-{secrets.token_hex(2)}"
    run = RUNS / run_id
    run.mkdir(parents=True)

    shared = [run / "shared" / name for name in config.swarm.shared]
    for folder in shared:
        folder.mkdir(parents=True)

    # Freeze what was launched: prompt files are read now, so later edits to
    # control/ can't change a run that already started. Every prompt also gets
    # told where things are - paths only exist once the run does.
    frozen = config.model_dump()
    can = frozen["grants"] = grants(config)  # what each agent may actually do, expanded once
    frozen["start"] = starters(config)
    frozen["budget_tokens"] = total_budget(config)  # the whole swarm's
    frozen["max_agents"] = caps.max_agents  # spawned agents count too
    frozen["project"] = str(project) if project else None
    if project:  # what it looked like before, to tell what the swarm changed
        (run / "project.json").write_text(json.dumps({"path": str(project), "before": manifest(project)}))
    for template, spec in zip(config.templates, frozen["templates"]):
        if template.prompt_file:  # created later, from what the file said now
            spec["prompt"], spec["prompt_file"] = (path.parent / template.prompt_file).read_text(), None
    if config.environment:  # a file named relative to the swarm file runs from where it is now
        frozen["environment"]["command"] = [
            str((path.parent / part).resolve()) if i and (path.parent / part).is_file() else part
            for i, part in enumerate(config.environment.command)]
        (run / "environment").mkdir()
    menu = {t["id"]: t for t in frozen["templates"]}
    ids = [a.id for a in config.agents]
    for agent, spec in zip(config.agents, frozen["agents"]):
        if agent.prompt_file:
            spec["prompt"] = (path.parent / agent.prompt_file).read_text()
            spec["prompt_file"] = None
        spec["prompt"] = spec["prompt"].rstrip() + "\n\n" + where_things_are(
            run, agent.id, ids, config.swarm.shared, can[agent.id], frozen["start"], menu, project=project,
            private=config.swarm.private) + in_the_world(config.environment and config.environment.name)
        spec["cwd"] = str(project) if PROJECT in can[agent.id]["write"] else None
        (run / "agents" / agent.id).mkdir(parents=True)
        spec["adapter"] = adapter_of(agent.command)  # what it is, before setup wraps the command
        spec["command"] = setup(run, agent.id, agent.command, can[agent.id], config.swarm.private,
                                project=spec["cwd"])
    (run / "swarm.json").write_text(json.dumps(frozen, indent=2))
    (run / "swarm.yaml").write_text(text)  # exactly what was launched

    REQUESTS.mkdir(parents=True, exist_ok=True)
    request = REQUESTS / f".{run_id}.tmp"
    request.write_text(json.dumps({"id": run_id}))
    request.rename(REQUESTS / f"{run_id}.json")  # the supervisor never sees half a request
    ensure_supervisor()
    return run_id


def hiding(run, me, can, private):
    """What an agent may not read, and what it may read in there anyway. All of ~/.neural-swarms
    is hidden - other runs, launch requests, and in its own run the event log, the other agents'
    homes (their transcripts) and settings, the launched file with everyone's prompts - except
    the agents' folders (only its own when the swarm is private) and the shared folders its grant
    reads. Hiding whole folders, not a list of files, also covers agents spawned later."""
    run = Path(run).resolve()
    readable = [] if private else [run / "agents"]
    readable += [run / "shared" / name for name in can.get("read", [])]
    # Its own error log: the harness hands it over as stderr, and Node won't even start if it
    # can't look at the file its stderr goes to.
    readable.append(run / "logs" / f"{me}.stderr")
    return [HOME.resolve() if HOME.resolve() in run.parents else run], readable


def setup(run, me, command, can, private=False, project=None):
    """The command that starts an agent, after giving neural-code its settings and home.

    neural-code may write only inside its own folder; the settings let it write the
    shared folders its policies allow (its permission check and its OS sandbox both
    read them). They live outside the agent's folder, so it can't edit them. Its home
    is inside the run too: no skills, settings or sessions of yours leak in. (Keys come
    in through the environment - see agent_env - and are never written here.)

    Claude Code and Codex have no sandbox of their own: they run under sandbox-exec, with a home
    inside the run (see sandbox.py). Their `network` grant is a tool policy, not a kernel one."""
    command = [shutil.which(command[0]) or command[0], *command[1:]]  # the installed program, found now
    write, network = can["write"], can.get("network", True)
    hide, readable = hiding(run, me, can, private)
    if adapter_of(command) in SANDBOXED:
        return sandbox_wrap(command, adapter_of(command), run, me, write, project, hide=hide, readable=readable)
    if Path(command[0]).name != "neuralcode":
        return command
    # Its own folder in the run (its outbox is there, even when it works in the project), and the
    # shared folders it may write. The project needs no entry: it is the working directory then.
    folders = [str(run / "agents" / me)] + [str(run / "shared" / name) for name in write if name != PROJECT]
    settings = run / "settings" / f"{me}.json"
    settings.parent.mkdir(exist_ok=True)
    # Nobody is there to answer neural-code's "may I run this?" (the harness says no to every
    # question), so it may run any command: its OS sandbox decides what a command can touch, and
    # its own never-list (rm, git push/reset/clean, curl, ...) still holds.
    settings.write_text(json.dumps(
        {"permissions": {"write_paths": folders, "bash": {"*": "allow"}},
         "sandbox": {"write_paths": folders, "network": bool(network),
                     "deny_read": [str(p) for p in hide], "allow_read": [str(p) for p in readable]}},
        indent=2))
    home = run / "homes" / me
    home.mkdir(parents=True, exist_ok=True)
    return [*command, "--settings", str(settings), "--home", str(home)]


def in_the_world(name):
    """The prompt's note on the environment, if the swarm has one."""
    if not name:
        return ""
    return "\n".join(["", "", f"## The `{name}` environment", "",
                      f"You act in a shared world through the tools of the `{name}` MCP server, next to send_message.",
                      f"Messages from `{name}` come from that world, not from a teammate: don't reply to them with",
                      "send_message, use its tools. Everything you need to know about it, its tools tell you."])


def where_things_are(run, me, team, shared, can, start, templates, parent=None, project=None, private=False):
    """The part of every prompt the harness writes: where things are, and who you may talk to.

    team: every agent that exists now. can: this agent's grants. templates: what may be
    spawned, by id. parent: who created this agent, if it was spawned. project: the user's folder."""
    others = [a for a in team if a != me]
    lines = ["## Where things are (added by the harness)", ""]
    if project and PROJECT in can["write"]:
        lines += [f"You are `{me}`. Your working directory is the user's project, {project}/ - you edit it",
                  "directly: these are the user's real files, and your changes are the result. Work like a careful",
                  "engineer in someone's repo: change what the task needs, keep the style, run the tests. Don't",
                  "commit, push or create branches; the user reviews and commits.",
                  f"Your scratch folder (notes, drafts, nothing the user needs) is {run / 'agents' / me}/."]
    else:
        lines += [f"You are `{me}`. Your folder is {run / 'agents' / me}/ - your working directory. Keep your own work there."]
        if project:
            lines += ["", f"The user's project is {project}/. You can read it, not change it."]
    if can.get("network", True):
        lines += ["", "You have internet access (to download packages, read docs, call services)."]
    else:
        lines += ["", "You have no internet access."]
    readable = can.get("read", shared)
    if private:
        lines += ["", "Your teammates. Their folders are private: you can't read them, and they can't read yours:"]
        lines += [f"- `{o}`" for o in others]
    else:
        lines += ["", "Your teammates. You can read their folders, not write in them:"]
        lines += [f"- `{o}`: {run / 'agents' / o}/" for o in others]
    if [s for s in shared if s in readable]:
        lines += ["", "Shared folders you can read:" if private else "Shared folders - everyone can read them:"]
        lines += [f"- {run / 'shared' / name}/" + (" (you can write here)" if name in can["write"] else " (read only for you)")
                  for name in shared if name in readable]
    if parent:
        lines += ["", f"`{parent}` created you for a task: it's the message below. Reply to `{parent}` when you're done."]
    elif len(start) == len(team):
        lines += ["", "Everyone started when you did, so a teammate's file may not exist yet."]
    else:
        asleep = [o for o in others if o not in start]
        lines += ["", f"At the start only {', '.join(f'`{s}`' for s in start)} began working. The others "
                  f"({', '.join(f'`{o}`' for o in asleep)}) start the first time someone messages them."]
    may = can["send"]
    lines += ["", "## Talking to teammates", "",
              "Use the send_message tool. To wait for a teammate, END YOUR TURN: you'll be woken when a",
              "message arrives, in this same conversation. Don't poll, sleep or keep checking folders.",
              "When you need an answer, send with expect_reply=true. When you answer a message, set",
              "in_reply_to to its number. Say what you decided, why, and which file to read."]
    if len(may) < len(others) or templates:
        lines += ["", ("You may start a conversation with: " + ", ".join(f"`{m}`" for m in may) + ".") if may
                  else "You don't start conversations.",
                  "You can always reply to a teammate who messages you (once per message: in the turn you read it, or later for a request you haven't answered yet)."]
    spawn = can.get("spawn")
    if spawn:
        lines += ["", "## Creating teammates", "",
                  f"You can create new agents with the spawn_agent tool, at most {spawn['max']} in this run. Templates:"]
        for t in spawn["templates"]:
            role = next((line.strip() for line in templates[t]["prompt"].splitlines() if line.strip()), "")
            lines.append(f"- `{t}` ({templates[t]['budget_tokens']:,} tokens, taken from your budget): {role[:160]}")
        lines += ["Give each a short name and a task. It starts right away, with its template's role and your",
                  "task as a request from you; its reply wakes you. You and the agents you create can always",
                  "message each other. Create one only when the work really splits: each costs budget."]
    return "\n".join(lines)


def manifest(folder, limit=20_000):
    """{relative path: content hash} of the files in a folder: git's view (tracked + untracked, not
    ignored) if it is a git repo, else every file outside hidden and cache folders."""
    import hashlib

    try:
        listed = subprocess.run(["git", "-C", str(folder), "ls-files", "-co", "--exclude-standard", "-z"],
                                capture_output=True, check=True, timeout=30).stdout.decode().split("\0")
    except (subprocess.SubprocessError, OSError):
        skip = {"node_modules", "__pycache__", ".venv", "venv"}
        listed = [str(p.relative_to(folder)) for p in folder.rglob("*")
                  if p.is_file() and not any(part.startswith(".") or part in skip for part in p.relative_to(folder).parts)]
    out = {}
    for rel in [r for r in listed if r][:limit]:
        path = folder / rel
        if path.is_file() and not path.is_symlink():
            out[rel] = hashlib.sha1(path.read_bytes()).hexdigest() if path.stat().st_size < 5_000_000 \
                else f"{path.stat().st_size}:{path.stat().st_mtime}"
    return out
