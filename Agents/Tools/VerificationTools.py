from __future__ import annotations

import re
import shutil
from dataclasses import asdict, dataclass, field

from Agents.Sandbox.Process import ExecResult
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput


@dataclass
class Diagnostic:
    file: str
    line: int | None
    code: str
    message: str


@dataclass
class CheckResult:
    check: str
    status: str
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    diagnostics: list[Diagnostic] = field(default_factory=list)
    details: str = ""
    duration_s: float = 0.0
    command: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "pass"

    def render(self, max_diagnostics: int = 20) -> str:
        counts = ", ".join(f"{v} {k}" for k, v in
                           (("passed", self.passed), ("failed", self.failed),
                            ("errors", self.errors), ("skipped", self.skipped)) if v)
        lines = [f"{self.check}: {self.status.upper()}" + (f" ({counts})" if counts else "")
                 + f" in {self.duration_s:.2f}s"]
        for d in self.diagnostics[:max_diagnostics]:
            loc = f"{d.file}:{d.line}" if d.line else d.file
            lines.append(f"  {loc} [{d.code}] {d.message}")
        if len(self.diagnostics) > max_diagnostics:
            lines.append(f"  ... {len(self.diagnostics) - max_diagnostics} more")
        if self.details:
            lines.append(self.details)
        return "\n".join(lines)

    def to_output(self) -> ToolOutput:
        return ToolOutput(self.render(), is_error=not self.ok, kind="test",
                          data=asdict(self))


_SUMMARY_RE = re.compile(r"(\d+)\s+(passed|failed|error[s]?|skipped|xfailed|xpassed|deselected)")
_LOCATION_RE = re.compile(r"([\w./\\-]+\.py):(\d+): in (\w+)")
_SHORT_RE = re.compile(r"^(FAILED|ERROR)\s+([\w./\\-]+(?:::\S+)?)\s+-\s+(.*)$")


def parse_pytest(res: ExecResult) -> CheckResult:
    out = res.stdout + "\n" + res.stderr
    r = CheckResult("tests", "pass", duration_s=res.duration_s, command=res.command)
    tail = "\n".join(out.strip().splitlines()[-3:])
    for n, kind in _SUMMARY_RE.findall(tail):
        n = int(n)
        if kind == "passed":
            r.passed = n
        elif kind == "failed":
            r.failed = n
        elif kind.startswith("error"):
            r.errors = n
        elif kind == "skipped":
            r.skipped = n
    locations = {name: (f, int(ln)) for f, ln, name in _LOCATION_RE.findall(out)}
    for line in out.splitlines():
        m = _SHORT_RE.match(line.strip())
        if m:
            kind, file, test, msg = m.groups()
            lineno = locations.get((test or "").split("[")[0], (file, None))[1]
            r.diagnostics.append(Diagnostic(file, lineno, test or kind.lower(), msg or kind))
    if res.timed_out:
        r.status = "timeout"
    elif res.exit_code == 0:
        r.status = "pass"
    elif res.exit_code == 1:
        r.status = "fail"
    elif res.exit_code == 5:
        r.status = "error"
        r.details = "no tests were collected"
    else:
        r.status = "error"
    if r.status != "pass":
        r.details = r.details or _failure_section(out)
    return r


def _failure_section(out: str, max_lines: int = 60) -> str:
    lines = out.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith("=") and "FAILURES" in l)
    except StopIteration:
        start = max(0, len(lines) - max_lines)
    keep = [l for l in lines[start:] if l.strip()]
    if len(keep) > max_lines:
        keep = keep[:max_lines] + [f"... [{len(lines) - start - max_lines} more lines]"]
    return "\n".join(keep)


_RUFF_RE = re.compile(r"^([\w./\\-]+):(\d+):(\d+):\s+(\w+)\s+(.*)$")
_MYPY_RE = re.compile(r"^([\w./\\-]+):(\d+)(?::(\d+))?:\s+(error|note|warning):\s+(.*)$")
_PYCOMPILE_RE = re.compile(r"^(.*?\.py).*SyntaxError.*line (\d+)", re.IGNORECASE)


def parse_linter(res: ExecResult, tool: str) -> CheckResult:
    out = res.stdout + "\n" + res.stderr
    r = CheckResult("lint", "pass", duration_s=res.duration_s, command=res.command)
    for line in out.splitlines():
        m = _RUFF_RE.match(line.strip())
        if m:
            f, ln, col, code, msg = m.groups()
            r.diagnostics.append(Diagnostic(f, int(ln), code, msg))
            continue
        m = _PYCOMPILE_RE.search(line)
        if m:
            r.diagnostics.append(Diagnostic(m.group(1), int(m.group(2)), "SyntaxError", line.strip()))
    if res.timed_out:
        r.status = "timeout"
    elif res.exit_code == 0:
        r.status = "pass"
    elif res.diagnostics:
        r.status = "fail"
    else:
        r.status = "error"
        r.details = out.strip()[-2000:]
    return r


def parse_typecheck(res: ExecResult) -> CheckResult:
    out = res.stdout + "\n" + res.stderr
    r = CheckResult("typecheck", "pass", duration_s=res.duration_s, command=res.command)
    for line in out.splitlines():
        m = _MYPY_RE.match(line.strip())
        if m:
            f, ln, col, sev, msg = m.groups()
            r.diagnostics.append(Diagnostic(f, int(ln), sev, msg))
    if res.timed_out:
        r.status = "timeout"
    elif res.exit_code == 0:
        r.status = "pass"
    elif res.diagnostics:
        r.status = "fail"
    else:
        r.status = "error"
        r.details = out.strip()[-2000:]
    return r


def _which(ctx: ToolContext, program: str) -> str | None:
    if ctx.sandbox is not None and hasattr(ctx.sandbox, "which"):
        return ctx.sandbox.which(program)
    return shutil.which(program)


def _py(ctx: ToolContext) -> str:
    return getattr(ctx.sandbox, "python", "python") or "python"


def run_tests(ctx: ToolContext, target: str = "tests", timeout: int = 300) -> ToolOutput:
    """Run the pytest suite and return a normalised result.

    Args:
        target: Test path or node id, relative to the workspace root.
        timeout: Seconds before the run is killed.
    """
    if ctx.sandbox is None:
        raise ToolError("no sandbox configured")
    res = ctx.sandbox.run(f"{_py(ctx)} -m pytest {target} -x -q", timeout=timeout, cwd=".")
    return parse_pytest(res).to_output()


def run_linter(ctx: ToolContext, target: str = ".", timeout: int = 120) -> ToolOutput:
    """Run the linter (ruff) or a built-in syntax check when ruff is absent.

    Args:
        target: Path or glob to lint, relative to the workspace root.
        timeout: Seconds before the check is killed.
    """
    if ctx.sandbox is None:
        raise ToolError("no sandbox configured")
    if _which(ctx, "ruff"):
        res = ctx.sandbox.run(f"ruff check {target}", timeout=timeout, cwd=".")
        return parse_linter(res, "ruff").to_output()
    res = ctx.sandbox.run(
        f"{_py(ctx)} -c \"import compileall,sys; sys.exit(0 if compileall.compile_dir('.', quiet=2) else 1)\"",
        timeout=timeout, cwd=".")
    result = parse_linter(res, "compileall")
    result.check = "lint"
    return result.to_output()


def run_typecheck(ctx: ToolContext, target: str = ".", timeout: int = 300) -> ToolOutput:
    """Run the static type checker (mypy) when installed.

    Args:
        target: Path to check, relative to the workspace root.
        timeout: Seconds before the check is killed.
    """
    if ctx.sandbox is None:
        raise ToolError("no sandbox configured")
    if not _which(ctx, "mypy"):
        return ToolOutput("typecheck: UNAVAILABLE (mypy not installed)", kind="test",
                          data={"check": "typecheck", "status": "unavailable"})
    res = ctx.sandbox.run(f"mypy {target}", timeout=timeout, cwd=".")
    return parse_typecheck(res).to_output()


def build(ctx: ToolContext, timeout: int = 300) -> ToolOutput:
    """Compile all Python sources to verify the project builds.

    Args:
        timeout: Seconds before the build is killed.
    """
    if ctx.sandbox is None:
        raise ToolError("no sandbox configured")
    res = ctx.sandbox.run(
        f"{_py(ctx)} -m compileall -q .", timeout=timeout, cwd=".")
    result = CheckResult("build", "pass" if res.exit_code == 0 else "fail",
                         duration_s=res.duration_s, command=res.command,
                         details="" if res.exit_code == 0 else (res.stderr or res.stdout)[-2000:])
    if res.timed_out:
        result.status = "timeout"
    return result.to_output()


def register_verification_tools(registry) -> None:
    from Agents.HITL.Permission import Risk
    registry.register(run_tests, risk=Risk.WORKSPACE_WRITE)
    registry.register(run_linter, risk=Risk.WORKSPACE_WRITE)
    registry.register(run_typecheck, risk=Risk.WORKSPACE_WRITE)
    registry.register(build, risk=Risk.WORKSPACE_WRITE)
