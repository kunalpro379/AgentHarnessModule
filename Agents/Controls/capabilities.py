"""Can this user turn the internet switches on? Mirrors the tool factory: a switch is available only when the platform
granted the capability AND the local service behind it is reachable. Hosted Firecrawl is never used (WebTools enforces
a local URL); the browser is Vercel's agent-browser CLI."""
from __future__ import annotations

import shutil
from dataclasses import asdict, dataclass
from typing import Iterable, Optional


@dataclass
class Availability:
    granted: bool
    available: bool
    reason: str = ""
    engine: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _granted(caps: Optional[Iterable[str]], platform_scope: bool, *needed: str) -> bool:
    # Web tools are stricter than other tools: a missing capability list means "not granted" (see tool_policy).
    return bool(platform_scope or (caps is not None and any(c in set(caps) for c in needed)))


def probe_web(caps: Optional[Iterable[str]], platform_scope: bool) -> Availability:
    if not _granted(caps, platform_scope, "internet.web_search", "internet.fetch_url"):
        return Availability(False, False, "Internet access is not enabled for your role or plan.", "firecrawl-local")
    try:
        from Agents.Tools.WebTools import firecrawl_available

        if not firecrawl_available():
            return Availability(True, False, "The local Firecrawl service is not running. Start it (docker compose up) or set FIRECRAWL_URL.",
                                "firecrawl-local")
    except Exception as exc:                               # an import problem must not break the controls endpoint
        return Availability(True, False, f"Web tools could not be loaded: {exc}", "firecrawl-local")
    return Availability(True, True, "", "firecrawl-local")


def probe_browser(caps: Optional[Iterable[str]], platform_scope: bool) -> Availability:
    if not _granted(caps, platform_scope, "internet.browser"):
        return Availability(False, False, "Browser automation is not enabled for your role or plan.", "agent-browser")
    try:
        from Agents.Tools.BrowserTool import find_agent_browser

        found = find_agent_browser()
    except Exception:
        found = shutil.which("agent-browser") or shutil.which("agent-browser.cmd")
    if not found:
        return Availability(True, False, "agent-browser is not installed on the server (npm i -g agent-browser).", "agent-browser")
    return Availability(True, True, "", "agent-browser")
