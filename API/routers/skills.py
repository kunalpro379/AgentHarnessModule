from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query


def skills_router() -> APIRouter:
    r = APIRouter(prefix="/v1/skills", tags=["skills"])

    @r.get("/categories")
    async def list_categories():
        from Agents.Skills.SkillLoader import SkillLoader
        sl = SkillLoader()
        return {"total": len(sl.index), "categories": sl.categories()}

    @r.get("")
    async def list_skills(category: str | None = Query(default=None)):
        from Agents.Skills.SkillLoader import list_library_skills
        items = list_library_skills(category=category)
        return {"total": len(items), "skills": items}

    @r.get("/search")
    async def search_skills(
        q: str = Query(default=""),
        category: str | None = Query(default=None),
        limit: int = Query(default=10, ge=1, le=50),
    ):
        from Agents.Skills.SkillLoader import search_library_skills
        return {"query": q, "matches": search_library_skills(q, category=category, limit=limit)}

    @r.get("/{skill_id:path}")
    async def get_skill(skill_id: str, max_chars: int = Query(default=20000, ge=500, le=100000)):
        from Agents.Skills.SkillLoader import load_library_skill
        try:
            return load_library_skill(skill_id, max_chars=max_chars)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @r.post("")
    async def register_skill(body: dict[str, Any]):
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Skill name is required.")
        slug = "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in name.lower()).strip("-")
        category = "".join(c if c.isalnum() or c in ("-", "_") else "-" for c in str(body.get("category") or "custom").lower()).strip("-") or "custom"
        description = str(body.get("description") or "").strip() or f"Custom skill: {name}"
        content = str(body.get("content") or f"# {name}\n\n{description}\n").strip()
        target = Path(".agents") / "skills" / category / slug / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        full = (
            content
            if content.startswith("---")
            else f"---\nid: {category}/{slug}\nname: {slug}\ncategory: {category}\ndescription: {description}\n---\n\n{content}\n"
        )
        target.write_text(full, encoding="utf-8")
        return {"skill": {"id": f"{category}/{slug}", "name": slug, "category": category, "description": description, "path": str(target), "source": "workspace"}}

    return r
