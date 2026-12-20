"""The controls a user sets in the chat (sent with every message). Validated against the preset tables, so adding a
level or a flow needs no schema change. Unknown or missing values fall back to the defaults and are reported."""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Tuple

from pydantic import BaseModel, ConfigDict, Field

from Agents.Controls.presets import load_presets


class RunControls(BaseModel):
    model_config = ConfigDict(extra="ignore")

    flow: str = "general"
    thinking: str = "medium"
    web: bool = False                 # internet search + page reading through the local Firecrawl
    browser: bool = False             # interactive browser automation (Vercel agent-browser)
    accuracy: str = "standard"
    kb_relevance: str = "balanced"
    strict_flow: bool = True          # True: the agent may only follow the chosen flow

    @classmethod
    def defaults(cls) -> "RunControls":
        return cls(**load_presets()["defaults"])

    @classmethod
    def parse(cls, raw: Mapping[str, Any] | None, known_flows: List[str]) -> Tuple["RunControls", List[str]]:
        """Build controls from untrusted input. Returns the controls plus a list of human-readable corrections."""
        presets = load_presets()
        base = cls.defaults().model_dump()
        notices: List[str] = []
        data = dict(raw or {})
        for key, table in (("thinking", presets["thinking"]), ("accuracy", presets["accuracy"]), ("kb_relevance", presets["kb_relevance"])):
            val = data.get(key)
            if val is not None and val not in table:
                notices.append(f"Unknown {key.replace('_', ' ')} '{val}'; using '{base[key]}'.")
                data.pop(key)
        if data.get("flow") is not None and data["flow"] not in known_flows:
            notices.append(f"Unknown flow '{data['flow']}'; using the general flow.")
            data.pop("flow")
        for key in ("web", "browser", "strict_flow"):
            if key in data and not isinstance(data[key], bool):
                data[key] = str(data[key]).lower() in ("1", "true", "yes", "on")
        return cls(**{**base, **{k: v for k, v in data.items() if v is not None}}), notices
