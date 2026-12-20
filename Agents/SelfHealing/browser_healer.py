"""Harness-backed Browser Self-Healer consuming minimal E1..En context."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional

from Agents.LLM import with_retries
from Agents.Skills.SkillRegistry import SkillRegistry
from Webserver.HarnessBuilder import resolve_model

from Agents.Paths import skills_dir as _skills_dir

_SKILLS_ROOT = _skills_dir()


def heal_step_with_harness(
    failed_step: Dict[str, Any],
    error: str,
    fingerprint: Dict[str, Any],
    snapshot: Dict[str, Any],
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Proposes a replacement element_id from compact E1..En context via Base Harness model."""
    try:
        reg = SkillRegistry(_SKILLS_ROOT)
        skill = reg.get("browser-self-healer")
        system_prompt = reg.load(skill) if skill else "Select replacement element_id as JSON."
    except Exception:
        system_prompt = "Select replacement element_id from compact snapshot and return strict JSON."

    compact_fp = {
        k: fingerprint.get(k)
        for k in ("tag", "role", "accessibleName", "text", "label", "placeholder", "name", "testId", "domContext")
        if fingerprint.get(k)
    }
    user_payload = json.dumps(
        {"failedStep": failed_step, "error": error[:400], "fingerprint": compact_fp, "snapshot": snapshot},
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
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (resp.text or "").strip(), flags=re.MULTILINE)
        m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if m:
            cleaned = m.group(0)
        parsed = json.loads(cleaned)
        parsed["success"] = True
        return parsed
    except Exception as exc:
        return {"success": False, "error": f"Harness self-heal failed: {exc}"}
