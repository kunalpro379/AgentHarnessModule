from __future__ import annotations

import json
from pathlib import Path

from Agents.HITL.Permission import Risk
from Agents.Paths import skills_dir
from Agents.Tools.BaseTool import ToolContext, ToolError, ToolOutput

from .SkillHub import SkillHub, default_harness_skills_dir
from .SkillRegistry import SkillRegistry


def _skill_roots(workspace: str | Path) -> list[Path]:
    ws_skills = skills_dir(workspace)
    harness_skills = default_harness_skills_dir()
    roots = [harness_skills]
    if ws_skills != harness_skills:
        roots.append(ws_skills)
    return roots


def _registry(ctx: ToolContext) -> SkillRegistry:
    return SkillRegistry(_skill_roots(ctx.workspace))


def _hub(ctx: ToolContext) -> SkillHub:
    return SkillHub(target_skills_dir=default_harness_skills_dir(), extra_roots=_skill_roots(ctx.workspace))


def load_skill(ctx: ToolContext, name: str) -> ToolOutput:
    """Load a skill's full instructions before doing a task it covers.

    Args:
        name: Skill name as listed in the skills section, e.g. 'find-skills' or 'pr-create'.
    """
    registry = _registry(ctx)
    skill = registry.get(name)
    if skill is None:
        available = ", ".join(s.name for s in registry.list()) or "none"
        raise ToolError(f"unknown skill {name!r}; available skills: {available}")
    return ToolOutput(registry.load(skill))


def find_skills(ctx: ToolContext, query: str, include_remote: bool = True, owner: str = "") -> ToolOutput:
    """Discover relevant skills locally in .agents/skills and across skills.sh / curated GitHub registries.

    Args:
        query: Task or domain keywords (e.g. 'react performance', 'browser automation', 'pr review').
        include_remote: Also query skills.sh and curated GitHub skill repositories.
        owner: Optional GitHub owner filter (e.g. 'vercel-labs', 'anthropics').
    """
    res = _hub(ctx).search(query=query, include_remote=include_remote, owner=owner)
    return ToolOutput(json.dumps(res, indent=2))


def install_skill(ctx: ToolContext, source: str, skill_name: str = "") -> ToolOutput:
    """Install a skill from GitHub (owner/repo@skill or URL) or local directory into HarnessAgents/.agents/skills.

    Args:
        source: Package/repo specifier e.g. 'vercel-labs/agent-skills@react-best-practices' or GitHub URL.
        skill_name: Optional folder name override inside .agents/skills/.
    """
    res = _hub(ctx).install(source=source, skill_name=skill_name)
    if not res.get("success"):
        raise ToolError(res.get("error", "Skill installation failed"))
    return ToolOutput(json.dumps(res, indent=2))


def register_skill_tools(registry) -> None:
    registry.register(load_skill, risk=Risk.READ)
    registry.register(find_skills, risk=Risk.READ)
    registry.register(install_skill, risk=Risk.WORKSPACE_WRITE)


def skills_section(state) -> str:
    ws = getattr(state, "workspace", ".")
    task = getattr(state, "task", "")
    registry = SkillRegistry(_skill_roots(ws))
    skills = registry.list()
    if not skills:
        return ""

    lines = [
        "Skills (.agents/skills) — when a task matches a skill, call load_skill(name) FIRST. "
        "If no local skill fits, call find_skills(query) and install_skill(source) dynamically:"
    ]

    # Surface top task-matched skills first if task is present
    matched_names: set[str] = set()
    if task:
        for _, s in registry.match(task, top_k=5):
            matched_names.add(s.name)
            desc = f" — {s.description}" if s.description else ""
            lines.append(f"- [RECOMMENDED] {s.name}{desc}")

    for skill in skills:
        if skill.name in matched_names:
            continue
        desc = f" — {skill.description}" if skill.description else ""
        lines.append(f"- {skill.name}{desc}")
    return "\n".join(lines)
