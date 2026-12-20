"""Harness-backed Natural Query -> Element ID resolver & autonomous step planner."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from Agents.LLM import with_retries
from Agents.Skills.SkillRegistry import SkillRegistry
from Webserver.HarnessBuilder import resolve_model

from Agents.Paths import skills_dir as _skills_dir

_SKILLS_ROOT = _skills_dir()


def _load_skill_prompt(name: str, fallback: str) -> str:
    try:
        reg = SkillRegistry(_SKILLS_ROOT)
        skill = reg.get(name)
        if skill:
            return reg.load(skill)
    except Exception:
        pass
    return fallback


def _parse_json_reply(raw: str) -> Dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.MULTILINE)
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if m:
        cleaned = m.group(0)
    return json.loads(cleaned)


def resolve_selector_with_harness(
    query: str,
    snapshot: Dict[str, Any],
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolves a natural-language target query against a compact E1..En reference tree via Base Harness model."""
    system_prompt = _load_skill_prompt(
        "browser-selector-resolver",
        "Select the best matching element_id (content node) from the compact E1..En reference tree and return strict JSON.",
    ) + (
        "\n\nIMPORTANT BOUNDARY: You ONLY analyze the compact semantic reference tree (E1..En) "
        "and choose the matching element_id + action. Do NOT generate CSS/XPath selectors or pick selector strategies; "
        "selector synthesis and optimization run deterministically in Python."
    )
    user_payload = json.dumps({"query": query, "reference_tree": snapshot}, ensure_ascii=False)

    try:
        model = resolve_model(model_name)
        resp = with_retries(
            lambda: model.complete(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_payload},
                ],
                tools=[],
            )
        )
        parsed = _parse_json_reply(resp.text)
        parsed.pop("preferred_strategy", None)
        parsed["success"] = True
        return parsed
    except Exception as exc:
        # Graceful deterministic fallback to first ranked element if model is offline
        elements = snapshot.get("elements") or []
        if elements:
            top = elements[0]
            return {
                "success": True,
                "element_id": top.get("eid", "E1"),
                "action": "click",
                "need_more_context": False,
                "confidence": 0.65,
                "reasoning": f"Deterministic reference-tree fallback (model note: {exc})",
            }
        return {"success": False, "error": str(exc)}


def rank_selectors_with_harness(
    fingerprint: Dict[str, Any],
    candidates: List[Dict[str, Any]],
    model_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """AI-driven candidate reranking.

    Sends the element fingerprint + top deterministic candidates to the model
    and asks it to order them by predicted long-term stability. The model ONLY
    reorders — deterministic live validation still picks the final winner.
    Returns candidates in AI-preferred order; falls back to input order on any
    failure so the pipeline never blocks on the LLM.
    """
    if not candidates:
        return candidates
    slim = [
        {
            "selector": c.get("selector", ""),
            "strategy": c.get("strategy", ""),
            "score": c.get("score", 0),
            "stability": c.get("stability"),
            "fragile": c.get("fragile", False),
            "explanation": (c.get("explanation") or "")[:120],
        }
        for c in candidates[:15]
        if c.get("selector")
    ]
    if len(slim) < 2:
        return candidates
    system_prompt = (
        "You are a selector-stability expert for browser automation.\n"
        "Given an element fingerprint and a list of candidate selectors, rank the "
        "candidates by how unlikely they are to break on future page changes.\n"
        "Prefer: semantic roles/names, test ids, aria labels, form field semantics, "
        "landmark-scoped selectors. Avoid: positional nth-child, deep CSS chains, "
        "hashed/generated classes, dynamic ids, raw text matches, absolute xpath.\n"
        "Return ONLY valid JSON: {\"ranking\": [\"<selector>\", ...], "
        "\"reasoning\": \"<one sentence>\"} — every selector string must be copied "
        "verbatim from the candidates list."
    )
    user_payload = json.dumps(
        {"fingerprint": fingerprint, "candidates": slim}, ensure_ascii=False)
    try:
        model = resolve_model(model_name)
        resp = with_retries(
            lambda: model.complete(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_payload},
                ],
                tools=[],
            )
        )
        parsed = _parse_json_reply(resp.text)
        order = [str(s) for s in (parsed.get("ranking") or [])]
        if not order:
            return candidates
        by_sel = {c.get("selector"): c for c in candidates}
        head = [by_sel[s] for s in order if s in by_sel]
        seen = {c.get("selector") for c in head}
        return head + [c for c in candidates if c.get("selector") not in seen]
    except Exception:
        return candidates


def plan_exploration_step_with_harness(
    goal: str,
    history: List[Dict[str, Any]],
    snapshot: Dict[str, Any],
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Plans the next single browser step for an agentic goal using ONLY the compact E1..En reference tree."""
    system_prompt = (
        "You are the Hyperflow Base Harness Browser Agent.\n"
        "You inspect ONLY the compact semantic reference tree (E1..En) and decide the NEXT single step "
        "toward the user's goal, or set done=true when the goal is satisfied.\n"
        "NEVER write CSS/XPath selectors or pick selector strategies — Python handles selector resolution "
        "and background optimization automatically from your chosen element_id.\n"
        "Available actions: click, fill, clear_fill, select, check, uncheck, hover, "
        "extract_text, wait_visible, navigate, scroll.\n"
        "Use extract_text when the goal asks to read or report page content, then set done=true with final_summary. "
        "Use navigate with value=<full https URL> to open pages; fill/select with value=<text to enter>.\n"
        "Respond ONLY with valid JSON:\n"
        '{"done": false, "element_id": "E1", "action": "click", '
        '"value": "", "content_choice": "", "final_summary": "", "reasoning": ""}'
    )
    user_payload = json.dumps(
        {"goal": goal, "recent_history": history[-8:], "reference_tree": snapshot},
        ensure_ascii=False,
    )
    try:
        model = resolve_model(model_name)
        resp = with_retries(
            lambda: model.complete(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_payload},
                ],
                tools=[],
            )
        )
        parsed = _parse_json_reply(resp.text)
        parsed.pop("preferred_strategy", None)
        parsed["success"] = True
        return parsed
    except Exception as exc:
        return {"success": False, "done": True, "error": str(exc)}
