"""The `agentverse-swarm` CLI: init, providers, validate, launch, wait,
watch, ls, stop, up, down, run.
"""
import argparse
import asyncio
import json
import shutil
import signal
import sys
from pathlib import Path

from pydantic import ValidationError

from . import providers
from .agents import agent_env
from .config import Caps
from .home import HOME
from .launch import launch
from .runner import run_swarm
from .supervisor import down, stop, supervisor, supervisor_url, up
from .views import ls, show, wait, watch


HERE = Path(__file__).resolve().parent  # skill/, web/, environments/


def init():
    """Install the neural-swarm-god skill for Claude Code and neural-code, and show which providers are set up."""
    skill = HERE / "skill" / "neural-swarm-god"
    for skills in (Path.home() / ".claude" / "skills", Path.home() / ".agents" / "skills"):
        target = skills / "neural-swarm-god"
        if target.is_symlink() and target.resolve() == skill.resolve():
            print(f"✓ skill: {target}")
            continue
        if target.exists() and not target.is_symlink():
            if "name: neural-swarm-god" not in (target / "SKILL.md").read_text(errors="replace"):
                print(f"✗ {target} exists and isn't ours: left alone")
                continue
            shutil.rmtree(target)  # an older copy of ours
        elif target.is_symlink():
            target.unlink()  # a link to another copy of ours
        skills.mkdir(parents=True, exist_ok=True)
        target.symlink_to(skill)  # a link, not a copy: it stays the installed version's skill
        print(f"✓ skill installed: {target} -> {skill}")
    print("\nproviders (set one up with `agentverse-swarm providers`):")
    providers.show()
    print()
    print(f"✓ runs will live in {HOME}")
    print("Now open Claude Code (or neural-code) in a project and ask it to use a swarm.")
def main():
    parser = argparse.ArgumentParser(prog="agentverse-swarm", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init")
    commands.add_parser("providers", add_help=False)  # its own parser: see providers.py
    commands.add_parser("validate", add_help=False)  # its own parser: see validate.py
    p = commands.add_parser("launch")
    p.add_argument("file", help="a swarm file, or - to read it from stdin")
    p.add_argument("--project", help="your folder: agents with `write: [project]` edit it directly")
    p.add_argument("--max-agents", type=int, default=Caps().max_agents)
    p.add_argument("--max-tokens", type=int, default=Caps().max_total_tokens)
    p = commands.add_parser("wait")
    p.add_argument("id")
    p.add_argument("--timeout", type=int, default=240, help="seconds; 0 just looks (exit 124: still running)")
    p.add_argument("--json", action="store_true")
    p = commands.add_parser("watch")
    p.add_argument("id")
    p.add_argument("--agent", help="only this agent")
    commands.add_parser("ls")
    commands.add_parser("stop").add_argument("id")
    commands.add_parser("up").add_argument("--port", type=int, default=8642)
    commands.add_parser("down")
    commands.add_parser("run").add_argument("id")  # what the supervisor starts
    if sys.argv[1:2] == ["validate"]:
        from .validate import main as check
        return check(sys.argv[2:])
    if sys.argv[1:2] == ["providers"]:
        try:
            return providers.main(sys.argv[2:], lambda: agent_env(keys=True))
        except (KeyboardInterrupt, EOFError):
            sys.exit("\nstopped")
        except (ValueError, PermissionError) as broken:
            sys.exit(str(broken))
    args = parser.parse_args()

    if args.command == "init":
        init()
    elif args.command == "up":
        try:
            up(args.port)
        except KeyboardInterrupt:
            print("\nsupervisor down (running swarms keep going)")
    elif args.command == "down":
        down()
    elif args.command == "launch":
        text = sys.stdin.read() if args.file == "-" else None
        try:
            run_id = launch(args.file, Caps(max_agents=args.max_agents, max_total_tokens=args.max_tokens), text,
                            args.project)
        except (ValidationError, ValueError) as broken:
            sys.exit(f"not launched:\n{broken}")
        except PermissionError as walled:
            sys.exit(f"not launched: can't write {walled.filename} (sandboxed?). Run the same command in a terminal.")
        print(run_id)
        url = supervisor_url()
        if url:
            print(f"follow it: {url}/#/run/{run_id}", file=sys.stderr)
        elif not supervisor():
            print("note: no supervisor came up (sandboxed?). Run `agentverse-swarm up` in a terminal.", file=sys.stderr)
        print(f"wait for it: agentverse-swarm wait {run_id}", file=sys.stderr)
    elif args.command == "wait":
        code, info = wait(args.id, args.timeout)
        print(json.dumps(info, indent=2) if args.json else show(info))
        sys.exit(code)
    elif args.command == "watch":
        try:
            watch(args.id, args.agent)
        except KeyboardInterrupt:
            pass
    elif args.command == "ls":
        ls()
    elif args.command == "stop":
        stop(args.id)
    elif args.command == "run":
        asyncio.run(run_swarm(args.id))
