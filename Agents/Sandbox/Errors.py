from __future__ import annotations


class SandboxTimeoutError(TimeoutError):
    def __init__(self, seconds: float | None, stdout: str = "",
                 stderr: str = "") -> None:
        super().__init__(f"Execution timed out after {seconds} seconds")
        self.stdout = stdout
        self.stderr = stderr


class SandboxAbortError(Exception):
    def __init__(self, stdout: str = "", stderr: str = "") -> None:
        super().__init__("Execution aborted")
        self.stdout = stdout
        self.stderr = stderr


class SandboxPathNotFoundError(FileNotFoundError):
    pass
