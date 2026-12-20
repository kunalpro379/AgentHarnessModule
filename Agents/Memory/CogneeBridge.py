"""Cognee Cognitive Memory Bridge (remember / recall / improve / forget) across 7 memory types.

Maps the 7 cognitive memory types to Cognee (when installed/enabled) AND to the
local Vector DB (Chroma/LanceDB/DocumentVectorIndex) + Knowledge Graph (MemoryGraph):

* ``episodic``    -> Sessions + graph memory
* ``semantic``    -> Knowledge graph + vector embeddings
* ``procedural``  -> Skills / workflows + custom memory modeling
* ``working``     -> Agent context + session handling
* ``short_term``  -> Session cache (STM)
* ``long_term``   -> Permanent graph memory + LTM
* ``prospective`` -> Custom reminders / intent records
"""
from __future__ import annotations

import importlib.util
import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Hyperflow.Memory.Cognee")

_ENTITY_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "about",
    "have", "has", "had", "will", "would", "could", "should", "user", "agent",
    "always", "never", "prefer", "prefers", "remember", "when", "what", "where",
}


def _extract_graph_concepts(text: str, limit: int = 3) -> List[str]:
    """Extract salient multi-character domain concepts/entities for Knowledge Graph linking."""
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_\-]{2,}", text or "")
    seen: set[str] = set()
    out: List[str] = []
    for tok in tokens:
        low = tok.lower()
        if low in _ENTITY_STOPWORDS or low in seen:
            continue
        seen.add(low)
        out.append(tok)
        if len(out) >= limit:
            break
    return out

COGNEE_MEMORY_TYPES = (
    "episodic",
    "semantic",
    "procedural",
    "working",
    "short_term",
    "long_term",
    "prospective",
)


def cognee_texts(results: Any, limit: int = 8) -> List[Dict[str, Any]]:
    """Flatten cognee.recall() entries (pydantic models or dicts) into {source, text} records."""
    out: List[Dict[str, Any]] = []
    for r in results or []:
        d = r.model_dump() if hasattr(r, "model_dump") else (r if isinstance(r, dict) else {"text": str(r)})
        text = ""
        for key in ("answer", "text", "content", "context", "search_result", "value"):
            v = d.get(key)
            if v:
                text = v if isinstance(v, str) else str(v)
                break
        if not text:
            text = str({k: v for k, v in d.items() if k not in ("source",)})[:600]
        out.append({"source": str(d.get("source") or "cognee"), "text": text[:1200]})
        if len(out) >= limit:
            break
    return out


class CogneeMemoryBridge:
    """Unified Cognee lifecycle API backed by local Vector DB + Knowledge Graph (+ native cognee if installed)."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    @staticmethod
    def cognee_installed() -> bool:
        return importlib.util.find_spec("cognee") is not None

    def status(self, user_id: str = "") -> Dict[str, Any]:
        rt = self.engine.cognee_runtime
        graph_stats = self.engine.get_memory_graph(user_id).get("stats", {}) if user_id else {}
        return {
            "engine": "cognee (in-process) + chroma vectors" if rt is not None else "local graph + chroma vectors",
            "cognee_installed": self.cognee_installed(),
            "cognee": rt.status() if rt is not None else {"runtime": "off"},
            "vector_backend": "chroma (memory tiers) + lancedb (cognee graph)" if rt is not None else "chroma",
            "supported_types": list(COGNEE_MEMORY_TYPES),
            "graph_stats": graph_stats,
        }

    def remember(
        self,
        user_id: str,
        text: str,
        *,
        memory_type: str = "semantic",
        session_id: str = "",
        importance: float = 0.65,
        due_label: str = "",
        priority: str = "normal",
        entity_ref: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        mtype = (memory_type or "semantic").strip().lower()
        if mtype not in COGNEE_MEMORY_TYPES:
            mtype = "semantic"
        clean = self.engine.sanitize((text or "").strip())
        if not clean:
            raise ValueError("Memory text cannot be empty.")

        now = time.time()
        mem_id = f"cog_{mtype}_{uuid.uuid4().hex[:10]}"
        meta = {"memory_type": mtype, "session_id": session_id, **(metadata or {})}

        # 1. Cognee graph memory: queued on the in-process runtime, in this user's own dataset (never shared)
        cognee_synced = self.engine.mirror_to_cognee(user_id, clean, memory_type=mtype, memory_id=mem_id)

        # 2. Route into the 7 local cognitive memory tiers + Vector DB + Knowledge Graph
        record_id = mem_id
        if mtype == "prospective":
            prosp = self.engine.prospective.add(
                user_id,
                clean,
                due_label=due_label,
                priority=priority,
                entity_ref=entity_ref,
                source=str((metadata or {}).get("source") or "user"),
            )
            record_id = prosp["id"]
            self.engine.vectors.upsert(
                user_id,
                record_id,
                "prospective",
                clean,
                importance=0.82 if priority == "high" else importance,
                confidence=0.95,
                t=now,
                metadata=meta,
            )
            self.engine.graph.link_from_root(
                user_id,
                relation="intends_to",
                dst_id=f"prospective:{record_id}",
                dst_kind="prospective",
                dst_label=clean[:72],
                weight_delta=1.0,
                evidence=due_label or "Prospective reminder / intent",
            )
        elif mtype in ("working", "short_term"):
            sid = session_id or "active_workspace"
            record_id = self.engine.stm.add(user_id, sid, mtype, clean, now=now)
            self.engine.vectors.upsert(
                user_id,
                record_id,
                mtype,
                clean,
                importance=importance,
                confidence=0.9,
                t=now,
                metadata=meta,
            )
            if mtype == "working":
                self.engine.graph.link_from_root(
                    user_id,
                    relation="active_working_context",
                    dst_id=f"working:{sid}",
                    dst_kind="working",
                    dst_label=clean[:72],
                    weight_delta=0.6,
                    evidence="Working memory context",
                )
        elif mtype == "episodic":
            item = self.engine.record_consultation_episode(
                user_id,
                clean,
                conversation_id=session_id,
                importance=importance,
                meta=meta,
            )
            record_id = item if isinstance(item, str) and item else (item.get("id") if isinstance(item, dict) else record_id)
        elif mtype == "procedural":
            self.engine.observe(user_id, clean, source="procedural")
            self.engine.vectors.upsert(
                user_id,
                record_id,
                "procedural",
                clean,
                importance=max(importance, 0.72),
                confidence=0.9,
                t=now,
                metadata=meta,
            )
            self.engine.graph.link_from_root(
                user_id,
                relation="follows_procedure",
                dst_id=f"proc:{record_id}",
                dst_kind="procedural",
                dst_label=clean[:72],
                weight_delta=0.9,
                evidence="Procedural skill / workflow memory",
            )
        else:
            # semantic or long_term -> permanent vector + knowledge graph + LTM
            self.engine.observe(user_id, clean, source=mtype)
            self.engine.vectors.upsert(
                user_id,
                record_id,
                mtype,
                clean,
                importance=importance,
                confidence=0.92,
                t=now,
                metadata=meta,
            )
            self.engine.graph.link_from_root(
                user_id,
                relation="knows_concept" if mtype == "semantic" else "permanent_memory",
                dst_id=f"{mtype}:{record_id}",
                dst_kind=mtype,
                dst_label=clean[:72],
                weight_delta=0.8,
                evidence=f"Cognee {mtype} memory",
            )

        # 3. Entity links. With Cognee attached, the LLM extracts real entities and relations (step 1), so the
        #    keyword fallback below would only add a second, worse copy of the same thing. It runs only without Cognee.
        src_node_id = f"{'prospective' if mtype == 'prospective' else ('working' if mtype in ('working', 'short_term') else ('proc' if mtype == 'procedural' else mtype))}:{session_id or record_id}"
        for concept in ([] if self.engine.cognee_runtime is not None else _extract_graph_concepts(clean)):
            concept_id = f"topic:{concept.lower()}"
            self.engine.graph.link(
                user_id,
                src_id=src_node_id,
                src_kind=mtype,
                src_label=clean[:72],
                relation="mentions_concept",
                dst_id=concept_id,
                dst_kind="topic",
                dst_label=concept,
                weight_delta=0.5,
                evidence=clean[:90],
            )

        # Every explicit remember is shown live, whichever tier stored it.
        self.engine.publish(user_id, "memory", memory_id=record_id, memory_type=mtype, text=clean[:160])
        return {
            "id": record_id,
            "memory_type": mtype,
            "text": clean,
            "cognee_synced": cognee_synced,
            "t": now,
        }

    def recall(
        self,
        user_id: str,
        query: str,
        *,
        memory_type: Optional[str] = None,
        top_k: int = 8,
    ) -> Dict[str, Any]:
        tiers = [memory_type] if memory_type and memory_type != "all" else None
        hits = self.engine.search_vector_memory(user_id, query, tiers=tiers, k=top_k)
        cognee_hits = cognee_texts(self.engine.cognee_runtime.recall(user_id, query, top_k=top_k)) \
            if self.engine.cognee_runtime is not None else []
        graph = self.engine.get_memory_graph(user_id)
        node_labels = {
            str(n.get("id")): str(n.get("label", "")).lower()
            for n in graph.get("nodes", [])
        }
        tokens = [t for t in (query or "").lower().split() if len(t) >= 2]
        graph_matches = [
            e
            for e in graph.get("edges", [])
            if not tokens
            or any(
                tok in str(e.get("relation", "")).lower()
                or tok in str(e.get("target", "")).lower()
                or tok in str(e.get("evidence", "")).lower()
                or tok in node_labels.get(str(e.get("target", "")), "")
                for tok in tokens
            )
        ][:top_k]
        return {
            "query": query,
            "vector_hits": hits,
            "graph_matches": graph_matches,
            "cognee_hits": cognee_hits,
        }

    def improve(self, user_id: str, analytics_repo: Any = None) -> Dict[str, Any]:
        """Run Cognee-style memory consolidation: dream_consolidate + native cognee.improve()."""
        dream = self.engine.dream_consolidate(user_id, analytics_repo=analytics_repo)
        rt = self.engine.cognee_runtime
        cognee_improved = bool(rt is not None and rt.improve_async(user_id))
        return {**dream, "cognee_improved": cognee_improved}

    def forget(self, user_id: str, memory_id: str, *, memory_type: Optional[str] = None) -> Dict[str, Any]:
        deleted = False
        if memory_type == "prospective" or memory_id.startswith("prosp_"):
            deleted = self.engine.prospective.delete(user_id, memory_id)
        else:
            deleted = self.engine.delete_item(user_id, memory_id)
        try:
            self.engine.vectors.delete(user_id, memory_id)
        except Exception:
            pass
        return {"deleted": deleted, "id": memory_id}
