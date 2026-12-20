from __future__ import annotations

import ast
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from Agents.Tools.BaseTool import ToolError

_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist",
              "build", ".harness", ".idea", ".vscode", "target", ".output",
              ".tanstack", ".wrangler", "DONTSEEMEE", ".next", ".cache",
              ".agents", ".sessions", "coverage"}


@dataclass
class Match:
    path: str
    line: int
    text: str


def iter_files(root: Path, glob: str | None = None) -> list[Path]:
    import os
    out = []
    root_str = str(root)
    for dirpath, dirnames, filenames in os.walk(root_str):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for f in filenames:
            p = Path(dirpath) / f
            rel = p.relative_to(root)
            if any(part in _SKIP_DIRS for part in rel.parts):
                continue
            if glob and not _glob_match(str(rel), glob):
                continue
            out.append(p)
    return sorted(out)


def _glob_match(path: str, pattern: str) -> bool:
    import fnmatch
    return fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(Path(path).name, pattern)


def search_python(root: Path, pattern: str, glob: str | None = None) -> list[Match]:
    import re
    try:
        rx = re.compile(pattern)
    except re.error as e:
        raise ToolError(f"invalid regex {pattern!r}: {e}") from None
    out = []
    for p in iter_files(root, glob):
        try:
            text = p.read_text(errors="replace")
        except (UnicodeDecodeError, OSError):
            continue
        if "\x00" in text[:4096]:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                out.append(Match(str(p.relative_to(root)), i, line))
    return out


def search_ripgrep(root: Path, pattern: str, glob: str | None = None) -> list[Match]:
    argv = ["rg", "--line-number", "--no-heading", "--color", "never",
            "--max-count", "200"]
    if glob:
        argv += ["--glob", glob]
    argv += ["-e", pattern, "."]
    res = subprocess.run(argv, cwd=root, capture_output=True, text=True, errors="replace", timeout=30)
    out = []
    for line in res.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[0] and parts[1].isdigit():
            out.append(Match(parts[0], int(parts[1]), parts[2]))
    return out


def search_gitgrep(root: Path, pattern: str, glob: str | None = None) -> list[Match]:
    argv = ["git", "grep", "-n", "-e", pattern]
    if glob:
        argv += ["--", glob]
    res = subprocess.run(argv, cwd=root, capture_output=True, text=True, errors="replace", timeout=30)
    out = []
    for line in res.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[1].isdigit():
            out.append(Match(parts[0], int(parts[1]), parts[2]))
    return out


def pick_backend(root: Path) -> str:
    if shutil.which("rg"):
        return "ripgrep"
    if shutil.which("git") and (root / ".git").exists():
        return "git-grep"
    return "python"


BACKENDS = {"ripgrep": search_ripgrep, "git-grep": search_gitgrep, "python": search_python}


def search(root: Path, pattern: str, glob: str | None = None,
           backend: str | None = None, max_results: int = 100) -> list[Match]:
    name = backend or pick_backend(root)
    fn = BACKENDS.get(name, search_python)
    try:
        matches = fn(root, pattern, glob)
    except ToolError:
        raise
    except Exception:
        matches = search_python(root, pattern, glob)
    return matches[:max_results]


@dataclass
class Symbol:
    name: str
    kind: str
    line: int
    signature: str


@dataclass
class FileSymbols:
    path: str
    symbols: list[Symbol] = field(default_factory=list)
    names_used: set[str] = field(default_factory=set)


class SymbolIndex:
    def __init__(self, root: Path, exts: tuple[str, ...] = (".py",)):
        self.root = Path(root)
        self.files: dict[str, FileSymbols] = {}
        self._build(exts)

    def _build(self, exts: tuple[str, ...]) -> None:
        for p in iter_files(self.root):
            if p.suffix not in exts:
                continue
            rel = str(p.relative_to(self.root))
            self.files[rel] = index_file(p, self.root)

    def definitions(self, name: str) -> list[tuple[str, int, str]]:
        out = []
        for path, fs in self.files.items():
            for s in fs.symbols:
                short = s.name.split(".")[-1]
                if short == name or s.name == name:
                    out.append((path, s.line, s.signature))
        return out

    def references(self, name: str) -> list[str]:
        out = []
        for path, fs in self.files.items():
            if name in fs.names_used:
                out.append(path)
        return out


def index_file(path: Path, root: Path) -> FileSymbols:
    rel = str(path.relative_to(root))
    fs = FileSymbols(rel)
    try:
        tree = ast.parse(path.read_text(errors="replace"))
    except (SyntaxError, ValueError, OSError):
        return fs
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fs.symbols.append(Symbol(node.name, "def", node.lineno, _signature(node)))
            _collect_names(node, fs.names_used)
        elif isinstance(node, ast.ClassDef):
            fs.symbols.append(Symbol(node.name, "class", node.lineno, f"class {node.name}"))
            _collect_names(node, fs.names_used)
    return fs


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = [a.arg for a in node.args.args]
    if node.args.vararg:
        args.append("*" + node.args.vararg.arg)
    if node.args.kwarg:
        args.append("**" + node.args.kwarg.arg)
    returns = ""
    if node.returns is not None:
        try:
            returns = ": " + ast.unparse(node.returns)
        except Exception:
            pass
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}({', '.join(args)}){returns}"


def _collect_names(node: ast.AST, names: set[str]) -> None:
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.add(child.id)
        elif isinstance(child, ast.Attribute):
            names.add(child.attr)
