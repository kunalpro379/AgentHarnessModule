"""The supervisor: one background process per user.

Watches `requests/` for launch requests, spawns one harness per run,
keeps a heartbeat and serves the web view. `down`/`stop` live here too.
"""
try:
    import fcntl
except ImportError:  # Windows: no flock; the heartbeat still dedupes
    fcntl = None
import json
import os
import signal
import socket
import subprocess
import sys
import time

from .home import HEARTBEAT, HOME, LOCK, LOG, REQUESTS, RUNS


def supervisor():
    """The running supervisor's heartbeat ({"pid", "url"}), or None if there isn't one."""
    try:
        if time.time() - HEARTBEAT.stat().st_mtime < 5:
            return json.loads(HEARTBEAT.read_text())
    except (OSError, ValueError):
        pass
    return None


def supervisor_url():
    """The web view's address if a supervisor is up, else None."""
    return (supervisor() or {}).get("url")


def ensure_supervisor(wait=10):
    """Start a supervisor in the background unless one is running. True if one is up.

    If we are inside a sandbox the supervisor would be too (and so would every agent),
    so it is better started by a launch from your own terminal or an unsandboxed agent."""
    if supervisor():
        return True
    try:  # no network means a sandbox, and the supervisor and every agent would inherit it
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
    except OSError:
        return False
    HOME.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as out:
        subprocess.Popen([sys.executable, "-m", "Agents.MultiAgents.SwarmHarness", "up"], stdout=out, stderr=out,
                         stdin=subprocess.DEVNULL, start_new_session=True)  # outlives us; ctrl-c here won't stop it
    deadline = time.time() + wait
    while time.time() < deadline:
        if supervisor():
            return True
        time.sleep(0.2)
    return False
def up(port=8642):
    """Start the web view, then a harness for every launch request. Ctrl-C to quit (runs keep going).

    One per user: a second one sees the lock and leaves."""
    from . import webview

    REQUESTS.mkdir(parents=True, exist_ok=True)
    lock = open(LOCK, "w")  # noqa: SIM115 - held for as long as we run
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB) if fcntl else None
    except BlockingIOError:
        print("a supervisor is already running", flush=True)
        return
    try:
        url = webview.serve(port)
    except OSError as busy:  # the port is taken: runs still work, just no web view
        url = None
        print(f"no web view ({busy}); runs still start", flush=True)
    print(f"supervisor up · {url or 'no web view'} · watching {REQUESTS}/ · ctrl-c to quit", flush=True)
    for request in REQUESTS.glob("*.claimed"):  # claimed by a supervisor that died before starting it
        if not (RUNS / request.stem / "harness.pid").exists():
            request.rename(request.with_suffix(".json"))
    running = {}
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # `agentverse-swarm down`
    try:
        supervise(url, running)
    finally:
        HEARTBEAT.unlink(missing_ok=True)


def supervise(url, running):
    while True:
        HEARTBEAT.write_text(json.dumps({"pid": os.getpid(), "url": url}))  # "I'm alive", and where to look
        for request in sorted(REQUESTS.glob("*.json")):
            claimed = request.with_suffix(".claimed")
            try:
                request.rename(claimed)  # atomic: one supervisor, one start
                run_id = json.loads(claimed.read_text())["id"]
            except (FileNotFoundError, ValueError, KeyError):
                continue
            out = open(RUNS / run_id / "harness.log", "w")  # noqa: SIM115 - the harness keeps it
            running[run_id] = subprocess.Popen(
                [sys.executable, "-m", "Agents.MultiAgents.SwarmHarness", "run", run_id],
                stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                start_new_session=True,  # its own process group: ctrl-c here doesn't kill it
            )
            claimed.unlink()
            print(f"▶ started {run_id}" + (f"    {url}/#/run/{run_id}" if url else ""), flush=True)
        for run_id, process in list(running.items()):
            if process.poll() is not None:
                print(f"■ finished {run_id}", flush=True)
                del running[run_id]
        time.sleep(0.5)
def down():
    beat = supervisor()
    if not beat:
        print("no supervisor is running")
        return
    try:
        os.kill(beat["pid"], signal.SIGTERM)
    except ProcessLookupError:
        HEARTBEAT.unlink(missing_ok=True)
    print("supervisor stopped (running swarms keep going)")


def stop(run_id):
    pid = RUNS / run_id / "harness.pid"
    if not pid.exists():
        sys.exit(f"{run_id} isn't running")
    os.kill(int(pid.read_text()), signal.SIGTERM)
    print(f"stopping {run_id}")
