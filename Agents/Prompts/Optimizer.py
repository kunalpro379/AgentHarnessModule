"""User prompt optimization, intent classification, and dynamic workflow routing."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class PromptOptimizationResult:
    original_prompt: str
    optimized_prompt: str
    detected_intent: str
    workflow_route: str
    extracted_entities: Dict[str, Any] = field(default_factory=dict)
    suggested_tools: List[str] = field(default_factory=list)
    hints: List[str] = field(default_factory=list)
    compression_ratio: float = 1.0


_WHITESPACE_RE = re.compile(r"[ \t]{2,}")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_APP_ID_RE = re.compile(r"(?:application|app|case)\s*(?:id|#|:)?\s*([A-Za-z0-9_-]{1,32})", re.I)
_LOAN_AMT_RE = re.compile(r"(?:loan|amount|amt|inr|rs\.?|₹)\s*[:=]?\s*([\d,]+(?:\.\d+)?)\s*(cr|crore|lakh|lakhs|l|k)?", re.I)
_CIBIL_RE = re.compile(r"(?:cibil|bureau|credit\s*score)\s*[:=]?\s*(\d{3})", re.I)


class PromptOptimizer:
    """Lightweight deterministic prompt optimizer & dynamic workflow router.

    Normalizes noisy user prompts, extracts structured entities (case/application IDs,
    loan amounts, CIBIL scores), selects the optimal execution route, and injects
    concise domain guidance without mutating user facts.
    """

    def __init__(self, *, domain: str = "general") -> None:
        self.domain = (domain or "general").strip().lower()

    @staticmethod
    def _clean_text(text: str) -> str:
        s = (text or "").strip()
        s = _WHITESPACE_RE.sub(" ", s)
        s = _MULTI_NEWLINE_RE.sub("\n\n", s)
        return s

    @staticmethod
    def _extract_entities(text: str) -> Dict[str, Any]:
        entities: Dict[str, Any] = {}
        if m := _APP_ID_RE.search(text):
            entities["application_id"] = m.group(1)
        if m := _LOAN_AMT_RE.search(text):
            raw = float(m.group(1).replace(",", ""))
            unit = (m.group(2) or "").lower()
            if unit in ("cr", "crore"):
                raw *= 10_000_000.0
            elif unit in ("l", "lakh", "lakhs"):
                raw *= 100_000.0
            elif unit == "k":
                raw *= 1_000.0
            entities["loan_amount"] = raw
        if m := _CIBIL_RE.search(text):
            entities["cibil_score"] = int(m.group(1))
        return entities

    def _classify_route(self, text: str, domain: str) -> tuple[str, str, List[str]]:
        low = text.lower()
        if domain == "credit_gpt":
            has_dms = any(k in low for k in ("dms", "document", "kyc", "pan", "aadhaar", "itr", "bank statement", "pdf", "extract"))
            has_sql = any(k in low for k in ("sql", "table", "query", "fcg", "fcreditgpt", "pool", "schema", "count", "list cases"))
            has_rules = any(k in low for k in ("rule", "eligibility", "policy", "threshold", "cibil", "bureau", "crs", "score"))
            has_report = any(k in low for k in ("memo", "report", "sanction", "cam", "pdf", "excel", "email", "draft"))
            has_full = any(k in low for k in ("underwrite", "underwriting", "assess", "full", "approve", "credit assessment"))

            if has_full or (has_dms and has_rules):
                return (
                    "credit_underwriting",
                    "full_underwriting",
                    ["query_credit_db", "list_dms_documents", "extract_dms_document", "run_credit_underwriting_graph", "generate_pdf_report"],
                )
            if has_dms and not has_sql and not has_rules:
                return (
                    "dms_extraction",
                    "dms_only",
                    ["list_dms_documents", "get_dms_document", "extract_dms_document"],
                )
            if has_sql and not has_dms and not has_rules:
                return (
                    "credit_sql_audit",
                    "sql_audit",
                    ["sql_list_tables", "sql_describe_table", "query_credit_db"],
                )
            if has_rules:
                return (
                    "rule_and_bureau_check",
                    "rule_and_bureau",
                    ["query_credit_db", "load_credit_skill", "safe_python_eval"],
                )
            if has_report:
                return (
                    "credit_memo_export",
                    "report_only",
                    ["query_credit_db", "generate_pdf_report", "generate_excel_file", "draft_email"],
                )
            return (
                "credit_underwriting",
                "full_underwriting",
                ["query_credit_db", "list_dms_documents", "run_credit_underwriting_graph"],
            )

        # General / Finance routing
        if any(k in low for k in ("excel", "spreadsheet", "workbook", "chart", "plot", "dashboard")):
            return ("excel_and_viz", "excel_automation", ["create_excel_workbook", "plot_excel_chart", "visualize_data"])
        if any(k in low for k in ("browse", "website", "url", "scrape", "search web", "internet")):
            return ("web_research", "web_research", ["browse_web"])
        if any(k in low for k in ("sql", "database", "table", "query")):
            return ("database_query", "sql_audit", ["sql_list_tables", "sql_describe_table", "sql_query"])
        return ("general_assistant", "standard", [])

    def optimize(
        self,
        prompt: str,
        *,
        domain: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> PromptOptimizationResult:
        eff_domain = (domain or self.domain or "general").strip().lower()
        cleaned = self._clean_text(prompt)
        entities = self._extract_entities(cleaned)
        if context:
            for k in ("application_id", "loan_amount", "cibil_score"):
                if k in context and k not in entities and context[k] is not None:
                    entities[k] = context[k]

        intent, route, tools = self._classify_route(cleaned, eff_domain)
        hints: List[str] = []
        if entities:
            hints.append("Entities: " + ", ".join(f"{k}={v}" for k, v in entities.items()))
        if tools:
            hints.append("Preferred tools: " + ", ".join(tools))
        hints.append(f"Route: {route}")

        optimized = cleaned
        if hints and cleaned:
            optimized = f"{cleaned}\n\n[Execution Hints | {' | '.join(hints)}]"

        ratio = round(len(cleaned) / max(1, len(prompt or cleaned)), 3)
        return PromptOptimizationResult(
            original_prompt=prompt,
            optimized_prompt=optimized,
            detected_intent=intent,
            workflow_route=route,
            extracted_entities=entities,
            suggested_tools=tools,
            hints=hints,
            compression_ratio=ratio,
        )
