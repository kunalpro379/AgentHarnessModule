from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query


def prompts_router() -> APIRouter:
    r = APIRouter(prefix="/v1/prompts", tags=["prompts"])

    @r.get("/categories")
    async def list_categories():
        from Agents.Prompts.PromptLoader import PromptLoader
        pl = PromptLoader()
        return {"total": len(pl.index), "categories": pl.categories()}

    @r.get("")
    async def list_prompts(
        category: str | None = Query(default=None),
        subcategory: str | None = Query(default=None),
    ):
        from Agents.Prompts.PromptLoader import list_library_prompts
        items = list_library_prompts(category=category, subcategory=subcategory)
        return {"total": len(items), "prompts": items}

    @r.get("/search")
    async def search_prompts(
        q: str = Query(default=""),
        category: str | None = Query(default=None),
        limit: int = Query(default=10, ge=1, le=50),
    ):
        from Agents.Prompts.PromptLoader import search_library_prompts
        return {"query": q, "matches": search_library_prompts(q, category=category, limit=limit)}

    @r.get("/{prompt_id:path}")
    async def get_prompt(prompt_id: str, max_chars: int = Query(default=24000, ge=500, le=100000)):
        from Agents.Prompts.PromptLoader import load_library_prompt
        try:
            return load_library_prompt(prompt_id, max_chars=max_chars)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    return r
