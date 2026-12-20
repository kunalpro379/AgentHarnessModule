from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

_SMART_POLICY = ("Flag calls that are destructive, irreversible, reach outside "
                 "the local environment, or handle secrets/credentials.")


def _load_cedar_file(path: str | Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return list(data.get("policies") or [])
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    return []


def _classifier_approver(policy_text: str,
                         human: Callable | None,
                         model: Any | None) -> Callable | None:
    if model is None:
        return human
    try:
        from Agents.Decision import LLMDecisionModel
        dec = LLMDecisionModel(model)
    except Exception:
        return human

    def _ask(name: str, arguments: dict, risk: Any) -> bool:
        state = json.dumps({"tool": name, "arguments": arguments or {},
                            "risk": getattr(risk, "name", str(risk))},
                           default=str)[:4000]
        try:
            result = dec.ask(state, {"review": {
                "question": ("Policy: " + policy_text +
                             "\nDoes this tool call need human review?"),
                "choices": ["no", "yes"]}})
            answer = str((result.answers or {}).get("review", "yes")).lower()
        except Exception:
            answer = "yes"
        if answer in ("no", "safe", "approve", "false"):
            return True
        return bool(human(name, arguments, risk)) if human else False

    return _ask


def resolve_interventions(spec: Any, *,
                          approver: Callable | None = None,
                          model: Any | None = None,
                          cedar_dir: str | Path | None = None
                          ) -> dict[str, Any]:
    """Resolve an interventions option into policy kwargs.

    Accepted forms (str or list):
      "off"          -> no human gate
      "ask"          -> HITL approver on gated calls
      "smart"        -> LLM classifier auto-approves safe calls, escalates risky
      "policy text"  -> natural-language risk policy via LLM classifier
      "file.cedar"   -> Cedar-style JSON policy file
      callable       -> used directly as approver
    Returns {"mode", "modes", "approver", "policies"}.
    """
    specs = spec if isinstance(spec, (list, tuple)) else [spec]
    approver_out = approver
    policies: list[dict] = []
    modes: list[str] = []
    for item in specs:
        if item is None:
            continue
        if callable(item) and not isinstance(item, str):
            approver_out = item
            modes.append("handler")
            continue
        text = str(item).strip()
        if not text:
            continue
        low = text.lower()
        if low == "off":
            modes.append("off")
            continue
        if low == "ask":
            modes.append("ask")
            continue
        if low == "smart":
            modes.append("smart")
            approver_out = _classifier_approver(_SMART_POLICY, approver_out,
                                                model) or approver_out
            continue
        if text.endswith(".cedar") or (cedar_dir and
                                       (Path(cedar_dir) / text).exists()):
            path = Path(text)
            if not path.is_absolute() and cedar_dir:
                path = Path(cedar_dir) / text
            try:
                policies.extend(_load_cedar_file(path))
                modes.append("cedar")
            except Exception:
                modes.append("cedar_error")
            continue
        modes.append("policy")
        approver_out = _classifier_approver(text, approver_out, model) \
            or approver_out
    if not modes:
        modes = ["default"]
    return {"mode": modes[-1] if len(set(modes)) == 1 else "mixed",
            "modes": modes, "approver": approver_out, "policies": policies}
