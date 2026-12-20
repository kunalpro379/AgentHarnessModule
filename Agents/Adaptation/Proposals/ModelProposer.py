from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from Agents.ContextMgmt.HarnessTree import HarnessTree
from Agents.LLM.Model import ModelProvider

_FILE_BLOCK = re.compile(
    r'<file\s+(?:name|path)="([^"]+)"[^>]*>(.*?)</file>', re.S | re.I
)

_MAX_FILE = 20_000
_MAX_ROLLOUT = 6_000
_MAX_DELIVERABLE = 4_000
_MAX_POOL_ITEM = 2_500
_MAX_TOTAL = 120_000


@dataclass
class ProposalReply:
    text: str
    edited: list[str] = field(default_factory=list)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "\n…[truncated]"


def _read(path: Path, limit: int) -> str:
    try:
        return _clip(path.read_text(encoding="utf-8", errors="replace"), limit)
    except OSError:
        return ""


def _normalize_component_path(raw_name: str) -> str:
    clean = raw_name.strip().replace("\\", "/").lstrip("/")
    if clean in ("SystemInstructions.md", "Guardrails.md", "ToolGuidance.md"):
        return f"prompts/{clean}"
    if "/" not in clean and clean.endswith(".md"):
        return f"prompts/{clean}"
    return clean


def gather_evidence(context_dir: Path) -> str:
    """Inline the evidence directory into prompt text for the proposer model."""
    parts: list[str] = []
    total = 0

    def add(section: str, text: str) -> None:
        nonlocal total
        if not text or total >= _MAX_TOTAL:
            return
        block = f"\n## {section}\n{text}"
        parts.append(block)
        total += len(block)

    add("Task", _read(context_dir / "task.md", 4_000))

    harness_dir = context_dir / "harness"
    if harness_dir.is_dir():
        for path in sorted(harness_dir.rglob("*")):
            if path.is_file() and path.suffix in (".md", ".py", ".json"):
                rel = path.relative_to(harness_dir).as_posix()
                add(f"Harness file: {rel}", _read(path, _MAX_FILE))

    rollouts = context_dir / "rollouts"
    if rollouts.is_dir():
        for path in sorted(rollouts.glob("*.md")):
            add(f"Trajectory: {path.stem}", _read(path, _MAX_ROLLOUT))

    deliverables = context_dir / "deliverables"
    if deliverables.is_dir():
        for path in sorted(deliverables.glob("*.md")):
            add(f"Deliverable: {path.stem}", _read(path, _MAX_DELIVERABLE))

    decisions = context_dir / "decisions"
    if decisions.is_dir():
        for path in sorted(decisions.glob("*.md")):
            add(f"Prior decision: {path.stem}", _read(path, 4_000))

    pool = context_dir / "pool"
    if pool.is_dir():
        for cand in sorted(pool.iterdir()):
            if not cand.is_dir():
                continue
            cand_files = [
                p.relative_to(cand / "harness").as_posix()
                for p in (cand / "harness").rglob("*")
                if p.is_file()
            ] if (cand / "harness").is_dir() else []
            add(f"Pool candidate: {cand.name}", "harness files: " + ", ".join(cand_files))
            add(f"Pool rollout: {cand.name}", _read(cand / "rollout.md", _MAX_POOL_ITEM))
            add(f"Pool deliverable: {cand.name}", _read(cand / "deliverable.md", _MAX_POOL_ITEM))

    library = context_dir / "library"
    if library.is_dir():
        for path in sorted(library.rglob("*.md"))[:20]:
            add(f"Library: {path.relative_to(library)}", _read(path, _MAX_POOL_ITEM))

    return "\n".join(parts)


class ModelProposer:
    def __init__(self, model: ModelProvider):
        self.model = model

    def call(self, mission: str, context_dir: Path, label: str) -> ProposalReply:
        evidence = gather_evidence(context_dir)
        instruction = (
            "You are proposing an edit to the Hyperflow .agents harness. You have no "
            "tools — everything you need is inline below.\n\n"
            "EDITABLE SURFACE (.agents/):\n"
            "  - prompts/SystemInstructions.md, prompts/Guardrails.md, prompts/ToolGuidance.md\n"
            "  - skills/<skill-name>/SKILL.md (domain procedures)\n"
            "  - scripts/<script_name>.py (deterministic Python helpers)\n"
            "  - subagents/roster.json (subagent definitions)\n\n"
            "OUTPUT CONTRACT — follow exactly:\n"
            "1. Prefer the smallest effective fix (e.g., a skill or script instead of prompt bloat).\n"
            "2. For every harness file you change or create, emit one block:\n"
            '   <file path="skills/my-skill/SKILL.md">\n'
            "   ...COMPLETE new file content...\n"
            "   </file>\n"
            "3. End with exactly one <notes>...</notes> block explaining the trajectory evidence.\n"
            "4. If no change is justified, emit no <file> blocks and explain in <notes>.\n\n"
            + mission
            + "\n\n## Evidence\n"
            + evidence
        )
        response = self.model.complete([{"role": "user", "content": instruction}], [])
        reply = ProposalReply(response.text or "")
        harness_dir = context_dir / "harness"
        harness_dir.mkdir(parents=True, exist_ok=True)
        for raw_name, content in _FILE_BLOCK.findall(reply.text):
            rel = _normalize_component_path(raw_name)
            if not HarnessTree.is_safe_rel_path(rel):
                continue
            target = harness_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content.strip() + "\n", encoding="utf-8")
            reply.edited.append(rel)
        return reply
