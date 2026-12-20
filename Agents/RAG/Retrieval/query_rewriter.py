"""Query rewriting & domain/Hinglish finance expansion for multi-query retrieval."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_FINANCE_SYNONYMS: Dict[str, str] = {
    r"\bmf\b": "Mutual Funds",
    r"\bsif\b": "Specialized Investment Funds",
    r"\bpms\b": "Portfolio Management Services",
    r"\baif\b": "Alternative Investment Fund",
    r"\baum\b": "Assets Under Management",
    r"\baua\b": "Assets Under Administration",
    r"\beod\b": "End of Day",
    r"\bemi\b": "Equated Monthly Instalment",
    r"\bdpd\b": "Days Past Due",
    r"\bipo\b": "Initial Public Offering",
    r"\bmtd\b": "Month to Date",
    r"\bytd\b": "Year to Date",
    r"\bfy\b": "Financial Year",
    r"\blakh\b": "lakh INR minimum threshold",
    r"\bhindi\b": "Hindi language",
    r"\bkya hai\b": "meaning definition rules",
    r"\bkitna\b": "minimum threshold amount",
}


class FinanceQueryRewriter:
    """Contextualizes follow-ups and generates domain-expanded query variants."""

    def rewrite(
        self,
        query: str,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> tuple[str, List[str]]:
        raw = (query or "").strip()
        effective = self._contextualize(raw, history)
        variants = [effective]

        expanded = effective
        for pat, repl in _FINANCE_SYNONYMS.items():
            if re.search(pat, expanded, re.I) and repl.lower() not in expanded.lower():
                expanded = f"{expanded} ({repl})"
        if expanded != effective:
            variants.append(expanded)

        return effective, variants

    @staticmethod
    def _contextualize(query: str, history: Optional[List[Dict[str, Any]]]) -> str:
        if not history:
            return query
        prior_users = [
            str(m.get("content", "")).strip()
            for m in history
            if m.get("role") == "user" and str(m.get("content", "")).strip()
        ]
        if prior_users and len(query.split()) <= 8 and prior_users[-1] != query:
            return f"{prior_users[-1][:240]}\nFollow-up: {query}"
        return query
