from __future__ import annotations

import re
from typing import Dict, List

from ..Security.StaticSecurityGate import StaticSecurityGate


class ProposalValidator:
    """Validates candidate harness edits across prompts, skills, scripts, and subagents."""

    def validate(self, tree: Dict[str, str]) -> List[str]:
        return StaticSecurityGate.scan_tree(tree)

    def notes(self, text: str) -> str:
        match = re.search(r"<notes>(.*?)</notes>", text, re.S)
        return match.group(1).strip() if match else text.strip()
