"""Dynamic next-step recommendations synthesized from a user's memory.

Inputs are plain data gathered by the memory engine: learned preferences, the memory graph
snapshot, HITL answers, recent conversation digests, vector hits from dream/procedural/
preference/summary tiers, uploaded datasets and the products the user works with.
Output records::

    {"id", "title", "reason", "prompt", "confidence", "source_tier", "tags"}
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, Iterable, List, Sequence

RECOMMENDATION_TIERS = ("dream", "procedural", "preference", "summary")


class Recommender:
    def __init__(self, *, default_format: str = "interactive chart + PDF summary") -> None:
        self.default_format = default_format

    def recommend(
        self,
        *,
        preferences: Sequence[Dict[str, Any]] = (),
        graph: Dict[str, Any] | None = None,
        hitl: Sequence[Dict[str, Any]] = (),
        threads: Iterable[Dict[str, Any]] = (),
        memory_hits: Sequence[Dict[str, Any]] = (),
        datasets: Sequence[Dict[str, Any]] = (),
        products: Sequence[str] = (),
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        recs: List[Dict[str, Any]] = []
        used: set[str] = set()

        def _add(title: str, reason: str, prompt: str, *, confidence: float, source_tier: str,
                 tags: List[str]) -> None:
            norm = prompt.strip().lower()
            if not norm or norm in used:
                return
            used.add(norm)
            recs.append({"id": f"rec_{uuid.uuid4().hex[:8]}", "title": title, "reason": reason, "prompt": prompt,
                         "confidence": round(min(0.99, confidence), 2), "source_tier": source_tier, "tags": tags})

        fmt_pref = next((p for p in preferences if p.get("key") == "deliverable_format"), None)
        lang_pref = next((p for p in preferences if p.get("key") == "language"), None)
        lang_suffix = f" (respond in {lang_pref['value']})" if lang_pref else ""

        # Strongest memory-graph hub + learned deliverable style
        top_nodes = [n for n in (graph or {}).get("nodes", []) if n.get("id") != "user:self"][:4]
        if top_nodes:
            lead = top_nodes[0]
            fmt_hint = fmt_pref["value"] if fmt_pref else self.default_format
            _add(f"Deep-dive on {lead['label']}",
                 f"Derived from your Memory Graph hub (weight {lead['weight']}) & learned style ({fmt_hint}).",
                 f"Analyze my recent focus on {lead['label']} using latest evidence and prepare a {fmt_hint}{lang_suffix}.",
                 confidence=0.88, source_tier="memory_graph", tags=[lead["kind"], lead["label"]])

        # Follow-up on the most recent conversation
        recent = sorted(threads, key=lambda x: -float(x.get("updated_at") or 0.0))
        if recent:
            t0 = recent[0]
            topics = ", ".join(t0.get("topics") or []) or t0.get("title") or "recent discussion"
            _add(f"Follow up: {str(t0.get('title') or 'Recent thread')[:48]}",
                 "Synthesized from your latest conversation digest & rolling summary.",
                 f"Continue our work on '{topics}': summarize next actions and generate a downloadable action brief{lang_suffix}.",
                 confidence=0.84, source_tier="summary", tags=["conversation_summary"])

        # Consolidated (dream/procedural) workflow patterns
        for dh in list(memory_hits)[:2]:
            if dh.get("tier") in ("dream", "procedural"):
                _add("Automate your consolidated workflow",
                     f"From Harness² {dh['tier']} memory: {dh['text'][:120]}",
                     f"Based on my recurring workflow pattern ({dh['text'][:90]}), create a formula-ready Excel workbook and scorecard cards{lang_suffix}.",
                     confidence=0.82, source_tier=str(dh["tier"]), tags=[str(dh["tier"])])

        # Interests clarified through HITL answers
        for h in list(hitl)[:2]:
            ans = str(h.get("answer") or "").strip()
            if ans and len(ans) > 2:
                _add(f"Tailored around '{ans[:32]}'",
                     f"Learned from your HITL clarification: {str(h.get('question') or '')[:80]}",
                     f"Prepare a customized analysis focused on '{ans}' matching my clarified preferences{lang_suffix}.",
                     confidence=0.91, source_tier="hitl_qa", tags=["hitl_learned"])

        # Uploaded datasets
        for ds in list(datasets)[:2]:
            name = str(ds.get("dataset_name") or ds.get("title") or "uploaded dataset")
            slug = str(ds.get("table_slug") or name)
            _add(f"Automate & visualize '{name[:34]}'",
                 "Matched your uploaded dataset against interactive Excel & AutoViz capabilities.",
                 f"Inspect dataset '{name}' (table {slug}), detect anomalies, and build a Vega-Lite dashboard + automated .xlsx model{lang_suffix}.",
                 confidence=0.85, source_tier="dataset", tags=["dataset", "autoviz"])

        # Cold start: nothing learned yet
        if not recs and products:
            prods_txt = " vs ".join(list(products)[:3])
            _add(f"Portfolio & opportunity scan ({prods_txt})",
                 "Initialized from your active product entitlements prior to memory build-up.",
                 f"Compare opportunities across {prods_txt} in my scope, render comparison cards, and ask me 1 preference question if helpful.",
                 confidence=0.72, source_tier="baseline", tags=list(products)[:3])
        return recs[:limit]
