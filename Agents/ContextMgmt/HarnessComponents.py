from __future__ import annotations

import re
from pathlib import Path

PROMPT_FILES = {
    "instructions": "SystemInstructions.md",
    "workflow": "SystemInstructions.md",
    "memory": "SystemInstructions.md",
}


class HarnessComponent:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        self.prompt_root = self.workspace / "Application" / "Prompts"

    def list(self) -> dict[str, str]:
        components = {}
        for path in sorted(self.prompt_root.glob("*.md")):
            components[path.name] = path.read_text(encoding="utf-8")
        return components

    def read(self, name: str) -> str:
        path = self.prompt_root / Path(name).name
        if not path.is_file():
            raise FileNotFoundError(path)
        return path.read_text(encoding="utf-8")

    def write(self, name: str, content: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*\.md", name):
            raise ValueError("component names must be Markdown files")
        path = self.prompt_root / name
        path.write_text(content, encoding="utf-8")
        return path

    def remove(self, name: str) -> None:
        path = self.prompt_root / Path(name).name
        if path.is_file():
            path.unlink()

    def materialise(self, destination: Path) -> Path:
        destination.mkdir(parents=True, exist_ok=True)
        for name, content in self.list().items():
            (destination / name).write_text(content, encoding="utf-8")
        return destination

    @staticmethod
    def from_directory(source: Path) -> dict[str, str]:
        return {
            path.name: path.read_text(encoding="utf-8")
            for path in sorted(Path(source).glob("*.md")) if path.is_file()
        }
