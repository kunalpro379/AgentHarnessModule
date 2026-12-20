from __future__ import annotations

import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Iterator

from .Process import ExecResult


def stream_exec(argv: list[str], cwd: Path, env: dict[str, str],
                timeout_s: float, capture_bytes: int = 1_000_000,
                label: str | None = None
                ) -> tuple[Iterator[tuple[str, str]], dict[str, Any]]:
    """Spawn a process and stream (stream, line) chunks.

    Returns (chunk_iterator, holder); holder["result"] holds the final
    ExecResult once iteration completes.
    """
    holder: dict[str, Any] = {}
    chunks = _stream(argv, cwd, env, timeout_s, capture_bytes, label, holder)
    return chunks, holder


def _stream(argv, cwd, env, timeout_s, capture_bytes, label, holder):
    start = time.monotonic()
    proc = subprocess.Popen(
        argv, cwd=str(cwd), env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    q: queue.Queue = queue.Queue()
    out_parts: list[str] = []
    err_parts: list[str] = []

    def reader(stream, tag, sink):
        try:
            for line in stream:
                sink.append(line)
                q.put((tag, line))
        except Exception:
            pass
        finally:
            q.put((tag, None))

    threading.Thread(target=reader, args=(proc.stdout, "stdout", out_parts),
                     daemon=True).start()
    threading.Thread(target=reader, args=(proc.stderr, "stderr", err_parts),
                     daemon=True).start()

    pending = {"stdout", "stderr"}
    timed_out = False
    try:
        while pending:
            if time.monotonic() - start > timeout_s:
                timed_out = True
                try:
                    proc.kill()
                except Exception:
                    pass
                break
            try:
                tag, line = q.get(timeout=0.1)
            except queue.Empty:
                if proc.poll() is not None and q.empty():
                    break
                continue
            if line is None:
                pending.discard(tag)
            else:
                yield tag, line
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
    stdout = "".join(out_parts)[-capture_bytes:]
    stderr = "".join(err_parts)[-capture_bytes:]
    holder["result"] = ExecResult(
        command=" ".join(str(a) for a in argv), exit_code=proc.returncode,
        stdout=stdout, stderr=stderr,
        duration_s=time.monotonic() - start, timed_out=timed_out,
        stdout_bytes=len(stdout), stderr_bytes=len(stderr))
