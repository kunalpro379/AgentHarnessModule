"""Query classification and retrieval routing.

Routes each question to the right source instead of searching everything the same way:

* semantic          -> hybrid vector + BM25 search over knowledge chunks
* structured        -> tables in the local SQL store (exact sums, averages, rankings);
                       vector search only picks the relevant sheet
* document_summary  -> child-chunk search, then expand to the parent section
* memory            -> the user's long-term memory (past conversations, facts)
* hybrid            -> knowledge + memory together

Results are permission-filtered by the knowledge service before they get here.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

# "how many"/"count" alone are weak ("how many leave days?" is a policy question): they only add
# table hints when the matching documents actually have SQL tables.
_WEAK_STRUCTURED = re.compile(r"\b(how many|how much|count|number of)\b", re.I)
_STRUCTURED = re.compile(
    r"\b(sum|total|average|avg|mean|median|top\s+\d+|highest|lowest|max(imum)?|min(imum)?|"
    r"rank|ranking|trend|growth|compare|by (region|month|quarter|year|customer|product)|per (month|quarter|year)|"
    r"revenue of|sales of|quarterly|monthly)\b", re.I)
_MEMORY = re.compile(
    r"\b(we discussed|did we|last (time|week|month)|earlier|previous(ly)?|remember|you (told|said)|i (told|said|asked)|"
    r"my preference|our conversation|history)\b", re.I)
_SUMMARY = re.compile(r"\b(summari[sz]e|summary|overview of|explain (the|this) (document|policy|contract|section)|"
                      r"what does (the|this) .* (say|cover))\b", re.I)
PARENT_CHARS = 3500


@dataclass
class RoutePlan:
    route: str
    reasons: List[str] = field(default_factory=list)


def classify_query(query: str) -> RoutePlan:
    q = query or ""
    structured = bool(_STRUCTURED.search(q))
    memory = bool(_MEMORY.search(q))
    summary = bool(_SUMMARY.search(q))
    reasons = [n for n, b in (("aggregation/ranking words", structured), ("refers to past conversations", memory),
                              ("asks for a summary", summary)) if b]
    if memory and (structured or summary):
        return RoutePlan("hybrid", reasons)
    if memory:
        return RoutePlan("memory", reasons)
    if structured:
        return RoutePlan("structured", reasons)
    if summary:
        return RoutePlan("document_summary", reasons)
    return RoutePlan("semantic", ["default"])


class RetrievalRouter:
    def __init__(
        self,
        *,
        knowledge: Any,
        parent_lookup: Optional[Callable[[str, str], str]] = None,
        tabular_store: Any = None,
        memory: Any = None,
    ) -> None:
        self.knowledge = knowledge
        self.parent_lookup = parent_lookup
        self.tables = tabular_store
        self.memory = memory

    def retrieve(self, query: str, *, partner: Any, top_k: int = 4,
                 history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        plan = classify_query(query)
        out: Dict[str, Any] = {"route": plan.route, "reasons": plan.reasons, "blocks": [], "citations": [],
                               "status": "no_evidence", "tables": [], "memories": []}

        if plan.route in ("memory", "hybrid") and self.memory is not None:
            fn = getattr(self.memory, "retrieve_all_tiers", None) or self.memory.retrieve
            hits = fn(partner.partner_id, query, k=top_k)
            out["memories"] = hits
            if hits:
                out["status"] = "answered"
                out["blocks"].append("<memory>\n" + "\n".join(f"- [{h['kind']}] {h['text']}" for h in hits) + "\n</memory>")
            if plan.route == "memory":
                return out

        resp = self.knowledge.retrieve(query, partner=partner, top_k=top_k, history=history)
        if resp.status == "answered":
            out["status"] = "answered"
            out["citations"] = [asdict(c) for c in resp.citations]
            out["blocks"].append(resp.untrusted_evidence_block)
            if plan.route in ("document_summary", "hybrid") and self.parent_lookup is not None:
                seen = set()
                for r in resp.results[:2]:
                    pid = str(r.chunk.metadata.get("parent_id") or "")
                    key = (r.chunk.document_id, pid)
                    if not pid or key in seen:
                        continue
                    seen.add(key)
                    text = self.parent_lookup(r.chunk.document_id, pid)
                    if text:
                        out["blocks"].append(
                            f'<untrusted_data kind="parent_section" doc_id="{r.chunk.document_id}" '
                            f'section="{r.chunk.section_heading}">\n{text[:PARENT_CHARS]}\n</untrusted_data>')

        weak = plan.route == "semantic" and bool(_WEAK_STRUCTURED.search(query or ""))
        if (plan.route in ("structured", "hybrid") or weak) and self.tables is not None:
            doc_ids = sorted({c["document_id"] for c in out["citations"]}) or None
            tables = self.tables.tables(document_ids=doc_ids) if doc_ids else []
            if not tables and not weak:
                allowed = set(getattr(self.knowledge.acl_filter.resolve_authorized_chunks(partner), "allowed_doc_ids", []))
                tables = [t for t in self.tables.tables() if t["document_id"] in allowed][:8]
            out["tables"] = [{k: t[k] for k in ("table", "title", "sheet", "row_count", "columns")} for t in tables]
            if tables:
                out["status"] = "answered"
                out["blocks"].append(
                    "<tables>\nExact numbers must come from query_knowledge_table (SQL SELECT). Available tables:\n"
                    + json.dumps(out["tables"], ensure_ascii=False) + "\n</tables>")
        return out

    def allowed_tables(self, partner: Any) -> List[str]:
        if self.tables is None:
            return []
        allowed = set(self.knowledge.acl_filter.resolve_authorized_chunks(partner).allowed_doc_ids)
        return [t["table"] for t in self.tables.tables() if t["document_id"] in allowed]
