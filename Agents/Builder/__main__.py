"""`python -m Agents.Builder <agentverse.yaml>` — build an agent from one YAML.

    python -m Agents.Builder agentverse.yaml            # build + start harness
    python -m Agents.Builder agentverse.yaml --dry-run  # resolve config only
    python -m Agents.Builder agentverse.yaml --dump     # print resolved config
    python -m Agents.Builder agentverse.yaml --task "fix the failing test"
    python -m Agents.Builder agentverse.yaml --chat     # interactive session
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

_SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class _Spinner:
    """Animated spinner on its own line while a blocking call runs."""

    def __init__(self, label: str = "Working"):
        self.label = label
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._t0 = time.monotonic()

    def __enter__(self):
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._animate, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=0.2)
        sys.stdout.write("\r" + " " * 100 + "\r")
        sys.stdout.flush()

    def _animate(self):
        i = 0
        while not self._stop.is_set():
            elapsed = time.monotonic() - self._t0
            frame = _SPINNER_FRAMES[i % len(_SPINNER_FRAMES)]
            sys.stdout.write(f"\r{frame} {self.label}… ({elapsed:.0f}s)")
            sys.stdout.flush()
            i += 1
            self._stop.wait(0.08)


def _clip(text: str, n: int = 300) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n] + "…"


def _print_event(ev) -> None:
    """Render one EventLog event as a readable console line."""
    d = ev.data or {}
    step = f"s{ev.step}"
    t = ev.type
    if t == "UserMessage":
        kind = d.get("kind")
        tag = f" [{kind}]" if kind else ""
        print(f"  › you{tag}: {_clip(d.get('content', ''), 200)}")
    elif t == "ModelResponse":
        text = _clip(d.get("text", ""), 200)
        calls = d.get("tool_calls") or []
        line = f"  ✦ model ({step}): {text}" if text else f"  ✦ model ({step})"
        if calls:
            names = ", ".join(c.get("name", "?") for c in calls)
            line += f"  → tools: {names}"
        print(line)
    elif t == "ToolCall":
        args = _clip(json.dumps(d.get("arguments", {}), default=str), 160)
        print(f"  ⚙ tool call ({step}): {d.get('name')}({args})")
    elif t == "ToolResult":
        mark = " ✗" if d.get("is_error") else ""
        print(f"  ⤷ result{mark} ({step}): {d.get('name')} → {_clip(d.get('content', ''), 200)}")
    elif t == "BackgroundTask":
        print(f"  ⏺ background ({step}): {d.get('name') or d.get('task_id')} "
              f"[{d.get('kind', '?')}] → {d.get('status')}")
    elif t == "BackgroundWait":
        print(f"  ⧗ background wait ({step}): {d.get('phase', '')}")
    elif t == "MultiAgent":
        print(f"  [multi-agent] ({step}): {_clip(json.dumps(d, default=str), 160)}")
    elif t == "Approval":
        print(f"  [approval] ({step}): {d.get('name')} risk={d.get('risk')} "
              f"allowed={d.get('allowed')} {d.get('reason', '')}")
    elif t == "Compaction":
        print(f"  [compaction] ({step}): context compacted")
    elif t == "ContextOffload":
        print(f"  [context-offload] ({step}): {d.get('strategies')}")
    elif t == "Checkpoint":
        print(f"  [checkpoint] ({step}): {d.get('label', d.get('sha', ''))}")
    elif t == "PrematureFinal":
        print(f"  [warn] premature final ({step}): agent tried to finish early, continuing")
    elif t == "MemorySync":
        print(f"  [memory-sync] ({step})")
    elif t == "Error":
        print(f"  ✗ ERROR ({step}): [{d.get('kind', '?')}] {_clip(d.get('message', ''), 300)}")
    elif t == "Final":
        print(f"  ✓ FINAL ({step}): status={d.get('status')} steps={d.get('steps')}")
        text = _clip(d.get("text", ""), 400)
        if text:
            print(f"    {text}")
    else:
        print(f"  · {t} ({step}): {_clip(json.dumps(d, default=str), 160)}")


def _watch_events(instance) -> None:
    if instance.event_log is not None:
        instance.event_log.subscribe(_print_event)


def _run_task(instance, task: str) -> None:
    _watch_events(instance)
    print(f"\n▶ task: {task}\n")
    with _Spinner("Agent working"):
        try:
            result = instance.harness.run(task)
        except Exception as e:
            print(f"\n✗ run failed: {e}")
            raise
    print("\n— run finished —")


def _chat(instance) -> None:
    _watch_events(instance)
    print("\nInteractive mode — type a task, 'quit' to exit.\n")
    while True:
        try:
            task = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not task or task.lower() in {"quit", "exit"}:
            break
        try:
            with _Spinner("Agent working"):
                instance.harness.run(task)
        except Exception as e:
            print(f"\n✗ run failed: {e}")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(prog="agentverse-builder",
                                     description="Build an AgentVerse agent from one YAML config.")
    parser.add_argument("file", help="agentverse YAML (agent + swarm + everything)")
    parser.add_argument("--dry-run", action="store_true",
                        help="resolve config/roster/patterns/swarm-plan without starting the harness")
    parser.add_argument("--dump", action="store_true", help="print the resolved config and exit")
    parser.add_argument("--task", "-t", metavar="TEXT",
                        help="run the harness on this task and stream events live")
    parser.add_argument("--chat", "-i", action="store_true",
                        help="interactive session — type tasks, watch events live")
    args = parser.parse_args(argv)

    from Agents.Builder import AgentVerseBuilder

    builder = AgentVerseBuilder(args.file)
    if args.dry_run:
        builder.without_harness()

    with _Spinner("Building agent (model, tools, memory, swarm)"):
        instance = builder.build()

    if args.dump:
        print(json.dumps(instance.config.to_dict(), indent=2, default=str))
        return 0

    summary = {
        "name": instance.config.name,
        "workspace": str(instance.workspace),
        "subagents": list(instance.roster),
        "patterns": instance.pattern_names,
        "swarm_run_id": (instance.swarm or {}).get("run_id"),
        "harness_started": instance.harness is not None,
        "events": str(instance.workspace / ".agents" / ".harness" / "events.jsonl"),
    }
    print(json.dumps(summary, indent=2))

    if instance.harness is None:
        return 0
    if args.task:
        _run_task(instance, args.task)
    elif args.chat:
        _chat(instance)
    else:
        print("\nNo task given — harness is idle. Re-run with --task \"...\" or --chat "
              "to see live events. Event log: " + summary["events"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
