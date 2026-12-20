from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath
from typing import Any

from .Process import ExecResult, Limits, network_wrapper, run_process, scrubbed_env


class Sandbox(ABC):
    name = "sandbox"

    def __init__(self, workspace: Path, limits: Limits | None = None,
                 extra_env: dict[str, str] | None = None):
        self.workspace = Path(workspace).resolve()
        self.limits = limits or Limits()
        self.extra_env = extra_env or {}

    @abstractmethod
    def run(self, command: str, timeout: float | None = None,
            cwd: str = ".") -> ExecResult:
        pass

    def resolve_cwd(self, cwd: str) -> Path:
        root = self.workspace
        full = (root / cwd).resolve() if cwd not in (".", "") else root
        if not full.is_relative_to(root):
            raise ValueError(f"cwd {cwd!r} escapes the workspace")
        return full


class SandboxRegistry:
    _backends: dict[str, type[Sandbox]] = {}

    @classmethod
    def register(cls, kind: str, backend: type[Sandbox]) -> None:
        cls._backends[kind] = backend

    @classmethod
    def create(cls, kind: str, workspace: Path, **kwargs: Any) -> Sandbox:
        if kind not in cls._backends:
            raise ValueError(f"unknown sandbox {kind!r}; available: {', '.join(cls._backends)}")
        return cls._backends[kind](workspace, **kwargs)

    @classmethod
    def kinds(cls) -> list[str]:
        return list(cls._backends)


class LocalSandbox(Sandbox):
    name = "local"

    def __init__(self, workspace: Path, limits: Limits | None = None,
                 extra_env: dict[str, str] | None = None,
                 copy_to_temp: bool = False, shell: str | None = None):
        super().__init__(workspace, limits, extra_env)
        self.shell = shell or ("cmd" if __import__("sys").platform == "win32" else "sh")
        self._temp_dir = None
        if copy_to_temp:
            import tempfile
            self._temp_dir = Path(tempfile.mkdtemp(prefix="harness_ws_"))
            import shutil
            shutil.copytree(self.workspace, self._temp_dir / "ws", dirs_exist_ok=True)
            self.workspace = (self._temp_dir / "ws").resolve()

    @property
    def python(self) -> str:
        import sys
        return sys.executable

    def env(self) -> dict[str, str]:
        return scrubbed_env(self.workspace, network=self.limits.network,
                             extra=self.extra_env)

    def _argv(self, command: str) -> list[str]:
        wrapper = network_wrapper()
        if self.shell == "sh":
            inner = ["/bin/sh", "-c", command]
        else:
            inner = ["cmd", "/c", command]
        return (wrapper or []) + inner

    def run(self, command: str, timeout: float | None = None,
            cwd: str = ".") -> ExecResult:
        workdir = self.resolve_cwd(cwd)
        argv = self._argv(command)
        return run_process(
            argv, cwd=workdir, env=self.env(),
            timeout_s=timeout or self.limits.timeout_s,
            memory_mb=self.limits.memory_mb,
            capture_bytes=self.limits.capture_bytes,
            label=command)

    def run_stream(self, command: str, timeout: float | None = None,
                   cwd: str = "."):
        from .Streaming import stream_exec
        workdir = self.resolve_cwd(cwd)
        return stream_exec(
            self._argv(command), cwd=workdir, env=self.env(),
            timeout_s=timeout or self.limits.timeout_s,
            capture_bytes=self.limits.capture_bytes, label=command)

    def _fs_path(self, path: str) -> Path:
        rel = str(path or ".").lstrip("/\\")
        full = (self.workspace / rel).resolve() if rel not in ("", ".") else self.workspace
        if not full.is_relative_to(self.workspace):
            raise ValueError(f"path {path!r} escapes the workspace")
        return full

    def read_file(self, path: str) -> str:
        from .Errors import SandboxPathNotFoundError
        p = self._fs_path(path)
        if not p.is_file():
            raise SandboxPathNotFoundError(str(p))
        return p.read_text(encoding="utf-8", errors="replace")

    def write_file(self, path: str, content: str) -> None:
        p = self._fs_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    def list_files(self, path: str = ".") -> list[str]:
        from .Errors import SandboxPathNotFoundError
        p = self._fs_path(path)
        if not p.exists():
            raise SandboxPathNotFoundError(str(p))
        if p.is_file():
            return [p.name]
        return sorted(x.relative_to(self.workspace).as_posix()
                      for x in p.rglob("*") if x.is_file())


class DockerSandbox(Sandbox):
    name = "docker"

    def __init__(self, workspace: Path, image: str = "python:3.12-slim",
                 limits: Limits | None = None, extra_env: dict[str, str] | None = None,
                 cpus: float = 1.0, pids_limit: int = 256,
                 name_prefix: str = "harness-"):
        super().__init__(workspace, limits, extra_env)
        self.image = image
        self.cpus = cpus
        self.pids_limit = pids_limit
        self.name_prefix = name_prefix

    def docker_argv(self, command: str, cwd: str = ".", name: str | None = None) -> list[str]:
        import os
        import uuid
        lim = self.limits
        root = self.workspace
        rel = self.resolve_cwd(cwd).relative_to(root)
        workdir = PurePosixPath("/workspace") / rel
        argv = ["docker", "run", "--rm", "-i",
                "--name", name or f"{self.name_prefix}{uuid.uuid4().hex[:8]}",
                "--user", f"{os.getuid()}:{os.getgid()}",
                "--network", "bridge" if lim.network else "none",
                "--cpus", str(self.cpus), "--pids-limit", str(self.pids_limit),
                "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
                "-v", f"{root}:/workspace:rw",
                "-w", str(workdir),
                "-e", "HOME=/workspace", "-e", "PYTHONDONTWRITEBYTECODE=1",
                "-e", "PYTHONUNBUFFERED=1"]
        for key, value in self.extra_env.items():
            argv += ["-e", f"{key}={value}"]
        if lim.memory_mb:
            argv += ["--memory", f"{lim.memory_mb}m", "--memory-swap", f"{lim.memory_mb}m"]
        if lim.file_size_mb:
            argv += ["--ulimit", f"fsize={lim.file_size_mb * 2**20}"]
        if lim.open_files:
            argv += ["--ulimit", f"nofile={lim.open_files}"]
        if lim.cpu_s:
            argv += ["--ulimit", f"cpu={lim.cpu_s}:{lim.cpu_s + 5}"]
        return argv + [self.image, "sh", "-c", command]

    def run(self, command: str, timeout: float | None = None,
            cwd: str = ".") -> ExecResult:
        import uuid
        name = f"{self.name_prefix}{uuid.uuid4().hex[:8]}"
        argv = self.docker_argv(command, cwd=cwd, name=name)

        def on_kill() -> None:
            import subprocess
            subprocess.run(["docker", "rm", "-f", name],
                           capture_output=True, timeout=10)

        return run_process(argv, cwd=self.workspace, env={},
                           timeout_s=timeout or self.limits.timeout_s,
                           memory_mb=None,
                           capture_bytes=self.limits.capture_bytes,
                           label=f"docker: {command}", on_kill=on_kill)

    def run_stream(self, command: str, timeout: float | None = None,
                   cwd: str = "."):
        import uuid
        from .Streaming import stream_exec
        name = f"{self.name_prefix}{uuid.uuid4().hex[:8]}"
        argv = self.docker_argv(command, cwd=cwd, name=name)

        def on_kill() -> None:
            import subprocess
            subprocess.run(["docker", "rm", "-f", name],
                           capture_output=True, timeout=10)

        chunks, holder = stream_exec(
            argv, cwd=self.workspace, env={},
            timeout_s=timeout or self.limits.timeout_s,
            capture_bytes=self.limits.capture_bytes, label=f"docker: {command}")
        holder["on_kill"] = on_kill
        return chunks, holder

    def _container_path(self, path: str) -> str:
        rel = str(path or ".").lstrip("/\\")
        if ".." in rel.split("/"):
            raise ValueError(f"path {path!r} escapes the workspace")
        return str(PurePosixPath("/workspace") / rel) if rel not in ("", ".") \
            else "/workspace"

    def _fs_exec(self, command: str) -> ExecResult:
        import uuid
        name = f"{self.name_prefix}{uuid.uuid4().hex[:8]}"
        argv = self.docker_argv(command, name=name)

        def on_kill() -> None:
            import subprocess
            subprocess.run(["docker", "rm", "-f", name],
                           capture_output=True, timeout=10)

        return run_process(argv, cwd=self.workspace, env={},
                           timeout_s=self.limits.timeout_s, memory_mb=None,
                           capture_bytes=self.limits.capture_bytes,
                           label=f"docker fs: {command}", on_kill=on_kill)

    def read_file(self, path: str) -> str:
        from .Errors import SandboxPathNotFoundError
        res = self._fs_exec(f"cat {self._container_path(path)}")
        if res.exit_code != 0:
            raise SandboxPathNotFoundError(f"{path}: {res.stderr.strip()}")
        return res.stdout

    def write_file(self, path: str, content: str) -> None:
        import base64
        b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
        target = self._container_path(path)
        res = self._fs_exec(
            f"mkdir -p {PurePosixPath(target).parent} && "
            f"echo {b64} | base64 -d > {target}")
        if res.exit_code != 0:
            raise SandboxPathNotFoundError(f"write failed: {res.stderr.strip()}")

    def list_files(self, path: str = ".") -> list[str]:
        from .Errors import SandboxPathNotFoundError
        res = self._fs_exec(
            f"find {self._container_path(path)} -type f 2>/dev/null | "
            "sed 's|^/workspace/||'")
        if res.exit_code != 0:
            raise SandboxPathNotFoundError(str(path))
        return sorted(x for x in res.stdout.splitlines() if x.strip())


class SSHSandbox(Sandbox):
    name = "ssh"

    def __init__(self, workspace: Path, host: str, user: str = "",
                 port: int = 22, key_path: str = "", remote_dir: str = "",
                 limits: Limits | None = None,
                 extra_env: dict[str, str] | None = None):
        super().__init__(workspace, limits, extra_env)
        self.host = host
        self.user = user
        self.port = port
        self.key_path = key_path
        self.remote_dir = remote_dir.rstrip("/")

    def _ssh_argv(self, remote_command: str) -> list[str]:
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                "-p", str(self.port)]
        if self.key_path:
            argv += ["-i", self.key_path]
        target = f"{self.user}@{self.host}" if self.user else self.host
        argv += [target, remote_command]
        return argv

    def run(self, command: str, timeout: float | None = None,
            cwd: str = ".") -> ExecResult:
        remote = command
        if self.remote_dir:
            remote = f"cd {self.remote_dir} && {command}"
        return run_process(self._ssh_argv(remote), cwd=self.workspace,
                           env=self.env(),
                           timeout_s=timeout or self.limits.timeout_s,
                           capture_bytes=self.limits.capture_bytes,
                           label=f"ssh: {command}")

    def run_stream(self, command: str, timeout: float | None = None,
                   cwd: str = "."):
        from .Streaming import stream_exec
        remote = command
        if self.remote_dir:
            remote = f"cd {self.remote_dir} && {command}"
        return stream_exec(self._ssh_argv(remote), cwd=self.workspace,
                           env=self.env(),
                           timeout_s=timeout or self.limits.timeout_s,
                           capture_bytes=self.limits.capture_bytes,
                           label=f"ssh: {command}")


SandboxRegistry.register("local", LocalSandbox)
SandboxRegistry.register("docker", DockerSandbox)
SandboxRegistry.register("ssh", SSHSandbox)
