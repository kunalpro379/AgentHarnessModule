"""StaticSecurityGate — Validates candidate harness edits before probing or promotion."""
from __future__ import annotations

import ast
import json
import re
from typing import Dict, List

from Agents.ContextMgmt.HarnessTree import HarnessTree

_DANGEROUS_PY_PATTERNS = (
    (re.compile(r"permissions\.json", re.I), "cannot modify permissions.json"),
    (re.compile(r"(NVIDIA_API_KEY|OPENAI_API_KEY|GEMINI_API_KEY|ANTHROPIC_API_KEY|os\.environ)", re.I), "cannot read environment secrets"),
    (re.compile(r"\b(eval|exec|__import__)\s*\("), "dynamic code execution disallowed in harness scripts"),
    (re.compile(r"shell\s*=\s*True"), "shell=True disallowed in harness scripts"),
)


class StaticSecurityGate:
    """Blocks unsafe paths, secret access, syntax errors, and policy tampering."""

    @staticmethod
    def scan_tree(tree: Dict[str, str]) -> List[str]:
        issues: List[str] = []
        for rel_path, content in tree.items():
            norm = rel_path.replace("\\", "/").lstrip("/")
            if not HarnessTree.is_safe_rel_path(norm):
                issues.append(f"{norm}: disallowed harness component path")
                continue
            if len(content) > 100_000:
                issues.append(f"{norm}: component exceeds 100,000 characters")
                continue
            if norm.endswith(".md") and ("{{" in content or "{%" in content):
                issues.append(f"{norm}: template delimiters not allowed in markdown")

            if norm.endswith(".py"):
                try:
                    ast.parse(content)
                except SyntaxError as exc:
                    issues.append(f"{norm}: Python syntax error ({exc.msg})")
                for pat, reason in _DANGEROUS_PY_PATTERNS:
                    if pat.search(content):
                        issues.append(f"{norm}: security policy violation ({reason})")

            if norm.endswith(".json"):
                try:
                    json.loads(content)
                except ValueError as exc:
                    issues.append(f"{norm}: invalid JSON ({exc})")

        return issues
