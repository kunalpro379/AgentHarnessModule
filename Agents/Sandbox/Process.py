from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class Limits:
    timeout_s: float = 60.0
    cpu_s: int | None = 120
    memory_mb: int | None = 2048
    file_size_mb: int | None = 256
    open_files: int | None = 1024
    network: bool = False
    capture_bytes: int = 1_000_000


@dataclass
class ExecResult:
    command: str
    exit_code: int | None
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False
    killed_reason: str | None = None
    stdout_bytes: int = 0
    stderr_bytes: int = 0

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.killed_reason is None


class _Capture:
    def __init__(self, cap: int):
        self.half = cap // 2
        self.head = bytearray()
        self.tail: deque[bytes] = deque()
        self.tail_len = 0
        self.total = 0

    def feed(self, chunk: bytes) -> None:
        self.total += len(chunk)
        room = self.half - len(self.head)
        if room > 0:
            self.head += chunk[:room]
            chunk = chunk[room:]
        if chunk:
            self.tail.append(chunk)
            self.tail_len += len(chunk)
            while self.tail_len - len(self.tail[0]) >= self.half:
                self.tail_len -= len(self.tail.popleft())

    def text(self) -> str:
        tail = b"".join(self.tail)
        dropped = self.total - len(self.head) - len(tail)
        mid = f"\n... [{dropped} bytes not captured] ...\n".encode() if dropped > 0 else b""
        return (bytes(self.head) + mid + tail).decode("utf-8", errors="replace")


def _pump(stream, capture: _Capture) -> None:
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            capture.feed(chunk)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _group_rss_mb(pgid: int) -> float:
    try:
        out = subprocess.run(["ps", "-g", str(pgid), "-o", "rss="],
                             capture_output=True, text=True, errors="replace", timeout=2)
        total = sum(int(x) for x in out.stdout.split() if x.strip().isdigit())
        return total / 1024.0
    except Exception:
        return 0.0


def kill_group(pgid: int, grace_s: float = 0.5) -> None:
    try:
        os.killpg(pgid, 15)
    except (ProcessLookupError, PermissionError, OSError):
        return
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError, OSError):
            return
        time.sleep(0.05)
    try:
        os.killpg(pgid, 9)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _rlimit_preexec(memory_mb: int | None, file_size_mb: int | None,
                    open_files: int | None, cpu_s: int | None) -> Callable[[], None] | None:
    if sys.platform == "win32":
        return None
    import resource

    def apply() -> None:
        if cpu_s:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 5))
        if memory_mb:
            resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 2**20, memory_mb * 2**20))
        if file_size_mb:
            resource.setrlimit(resource.RLIMIT_FSIZE, (file_size_mb * 2**20,) * 2)
        if open_files:
            resource.setrlimit(resource.RLIMIT_NOFILE, (open_files, open_files))
    return apply


_SAFE_ENV_KEYS = ("PATH", "PATHEXT", "SystemRoot", "SYSTEMROOT", "WINDIR",
                  "COMSPEC", "SYSTEMDRIVE", "LANG", "LC_ALL", "LC_CTYPE",
                  "TERM", "TMPDIR", "TEMP", "TMP", "HOME", "USERPROFILE",
                  "USERNAME", "USER", "LOGNAME", "SHELL", "PYTHONPATH",
                  "VIRTUAL_ENV", "CONDA_PREFIX", "NUMBER_OF_PROCESSORS")


def scrubbed_env(workspace: Path, network: bool = False,
                 extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    env.update(HOME=str(workspace), PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    if not network:
        env.update(HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", NO_PROXY="")
    if extra:
        env.update(extra)
    return env


def network_wrapper() -> list[str] | None:
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists():
        profile = '(version 1)(deny default)(allow process*)(allow file*)(allow sysctl*)(allow mach*)(allow network*)'
        profile = profile.replace("(allow network*)", "")
        return ["/usr/bin/sandbox-exec", "-p", profile]
    if sys.platform.startswith("linux") and shutil.which("unshare"):
        return ["unshare", "--net", "--map-root-user"]
    return None


def run_process(argv: list[str], cwd: Path, env: dict[str, str], timeout_s: float,
                preexec: Callable[[], None] | None = None, memory_mb: int | None = None,
                capture_bytes: int = 1_000_000, label: str | None = None,
                on_kill: Callable[[], None] | None = None,
                shell: bool = False) -> ExecResult:
    start = time.monotonic()
    if shell:
        argv = ["/bin/sh", "-c", argv[0] if len(argv) == 1 else " ".join(argv)] if sys.platform != "win32" else argv
    preexec_fn = preexec
    if preexec_fn is None and sys.platform != "win32":
        preexec_fn = _rlimit_preexec(memory_mb, None, None, None)
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=(sys.platform != "win32"),
                                preexec_fn=preexec_fn, shell=False,
                                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except FileNotFoundError as e:
        return ExecResult(command=label or " ".join(argv), exit_code=127,
                          stdout="", stderr=f"command not found: {e}",
                          duration_s=time.monotonic() - start)
    pgid = proc.pid
    out, err = _Capture(capture_bytes), _Capture(capture_bytes)
    readers = [threading.Thread(target=_pump, args=(proc.stdout, out), daemon=True),
               threading.Thread(target=_pump, args=(proc.stderr, err), daemon=True)]
    for t in readers:
        t.start()

    killed: str | None = None
    ticks = 0
    while proc.poll() is None:
        ticks += 1
        if time.monotonic() - start > timeout_s:
            killed = "timeout"
        elif sys.platform != "win32" and memory_mb is not None and ticks % 5 == 0 \
                and _group_rss_mb(pgid) > memory_mb:
            killed = "memory"
        if killed:
            if on_kill:
                on_kill()
            if sys.platform != "win32":
                kill_group(pgid)
            else:
                proc.kill()
            break
        try:
            proc.wait(timeout=0.05)
        except subprocess.TimeoutExpired:
            pass
    proc.wait()
    if sys.platform != "win32":
        kill_group(pgid, grace_s=0.1)
    for t in readers:
        t.join(timeout=2)
    return ExecResult(command=label or " ".join(argv),
                      exit_code=None if killed else proc.returncode,
                      stdout=out.text(), stderr=err.text(),
                      duration_s=time.monotonic() - start,
                      timed_out=killed == "timeout", killed_reason=killed,
                      stdout_bytes=out.total, stderr_bytes=err.total)
