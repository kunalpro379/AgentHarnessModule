"""MemoryEngine: the single multi-user memory facade of the agent platform.

Per user it composes:

* long-term memory - one ``AgentMemory`` per user (bitemporal facts, semantic/episodic/
  procedural items, hybrid retrieval, consolidation of tool trajectories into procedures),
  hydrated from and persisted to a ``LongTermBackend``
* short-term memory (``ShortTermMemory``) and conversation digests (``ConversationMemory``)
  over a tier backend (``STMBackend`` + ``ConversationBackend``)
* a semantic ``MemoryGraph``, a ``PreferenceStore`` and a ``HitlStore`` (per-user documents)
* ONE ``DocumentVectorIndex`` across all tiers (stm, semantic, episodic, procedural,
  preference, hitl_qa, summary, dream, graph_edge)
* ``Recommender`` (next-step suggestions) and ``ConversationSummarizer`` (LLM or fallback)
* dreaming (``dream_consolidate``): topic detection, baseline signals, duplicate pruning and
  procedure consolidation

Storage is injected; defaults are in-memory (or JSON files when ``workspace``/``user_root`` is
given). Applications extend the engine by passing backends/config and overriding the two
write-guard hooks ``sanitize`` and ``is_sensitive`` - not by re-implementing memory concepts.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from Agents.Memory.AgentMemory import AgentMemory
from Agents.Memory.CogneeBridge import CogneeMemoryBridge
from Agents.Memory.Consolidation.Consolidator import consolidate, error_signature
from Agents.Memory.Episodic.ConversationMemory import ConversationMemory
from Agents.Memory.Graph.MemoryGraph import MemoryGraph
from Agents.Memory.Hitl.HitlStore import HitlStore
from Agents.Memory.Index.DocumentIndex import DocumentVectorIndex
from Agents.Memory.MemoryConfig import MemoryConfig
from Agents.Memory.Preferences.PreferenceStore import PreferencePattern, PreferenceStore
from Agents.Memory.Procedural.Procedure import Procedure
from Agents.Memory.Prospective.ProspectiveStore import ProspectiveStore
from Agents.Memory.Recommendations.Recommender import RECOMMENDATION_TIERS, Recommender
from Agents.Memory.Records.Episode import Episode
from Agents.Memory.Records.MemoryItem import MemoryItem
from Agents.Memory.Semantic.Fact import Fact
from Agents.Memory.Stores.Backends import InMemoryLongTermBackend, InMemoryTierBackend, LongTermBackend
from Agents.Memory.Stores.UserFiles import (InMemoryUserDocStore, JsonUserFileStore,
                                                       UserDocumentStore, safe_id)
from Agents.Memory.Summaries.ConversationSummarizer import Complete, ConversationSummarizer
from Agents.Memory.Working.ShortTermMemory import ShortTermMemory
from Agents.Memory.Writing.Writer import MemoryEvent

logger = logging.getLogger(__name__)

# (user_id, analytics_source) -> (observation text, short signal) or None
BaselineProvider = Callable[[str, Any], Optional[Tuple[str, str]]]


class MemoryEngine:
    # Wording used in synthesized memories; subclasses may adapt it to their domain.
    root_label: str = "User"
    step_state: str = "User request"
    focus_template: str = "User focus areas across recent conversations: {focus}."
    # Episode text after these (lower-case) markers is the assistant's reply; topic detection
    # during dreaming only looks at the request part.
    request_markers: Tuple[str, ...] = ("\nassistant:",)
    threads_filename = "threads.json"
    dreams_filename = "dreams.jsonl"
    recommendations_filename = "recommendations.json"

    def __init__(
        self,
        long_term: Optional[LongTermBackend] = None,
        *,
        tier_backend: Any = None,
        config: Optional[MemoryConfig] = None,
        workspace: Optional[str | Path] = None,
        user_root: Optional[str | Path] = None,
        docs: Optional[UserDocumentStore] = None,
        embedder: Any = None,
        vector_dir: Optional[str | Path] = None,
        vector_collection: str = "user_memory",
        owner_key: str = "partner_id",
        complete: Optional[Complete] = None,
        summarizer: Optional[ConversationSummarizer] = None,
        recommender: Optional[Recommender] = None,
        preference_patterns: Optional[Sequence[PreferencePattern]] = None,
        topic_keywords: Optional[Dict[str, Sequence[str]]] = None,
        baseline_provider: Optional[BaselineProvider] = None,
        stm_max_turns: int = 12,
        stm_ttl_s: float = 6 * 3600,
    ) -> None:
        if workspace is not None:
            from Agents.Paths import memory_dir, sessions_dir

            user_root = user_root or (sessions_dir(workspace) / "users")
            vector_dir = vector_dir or (memory_dir(workspace) / "chroma_memory")
        self.repo: LongTermBackend = long_term if long_term is not None else InMemoryLongTermBackend()
        self.tier_backend = tier_backend if tier_backend is not None else InMemoryTierBackend()
        self.config = config or MemoryConfig(embedder="hashing", embedder_dim=256)
        self.docs: UserDocumentStore = docs or (JsonUserFileStore(user_root) if user_root else InMemoryUserDocStore())
        self.stm = ShortTermMemory(self.tier_backend, max_turns=stm_max_turns, ttl_s=stm_ttl_s)
        self.conversations = ConversationMemory(self.tier_backend)
        self.vectors = DocumentVectorIndex(self.docs, embedder=embedder, chroma_dir=vector_dir,
                                           collection_name=vector_collection, owner_key=owner_key)
        self.graph = MemoryGraph(self.docs, root_label=self.root_label, on_link=self._index_graph_edge)
        self.preferences = PreferenceStore(self.docs, patterns=preference_patterns)
        self.hitl = HitlStore(self.docs)
        self.prospective = ProspectiveStore(self.docs)
        self.cognee = CogneeMemoryBridge(self)
        from Agents.Memory.MemoryEvents import MemoryEventBus

        self.events = MemoryEventBus()
        self.cognee_runtime: Any = None          # set by attach_cognee(); None = local memory only
        self.recommender = recommender or Recommender()
        self.summarizer = summarizer or ConversationSummarizer(complete)
        self.topic_keywords: Dict[str, List[str]] = {k: list(v) for k, v in (topic_keywords or {}).items()}
        self.baseline_provider = baseline_provider
        self._lock = threading.RLock()
        # LLM fact extraction (second pass, background): the rules are fast and free but miss most phrasings.
        self.llm_facts = True
        self._fact_pool: Any = None
        self._fact_seen: Dict[str, float] = {}          # text hash -> time (skip repeats)
        self._fact_last: Dict[str, float] = {}          # user -> last LLM call (rate limit)
        self.fact_min_gap_s = 4.0
        self._cache: Dict[str, AgentMemory] = {}
        # Last persisted signature per row: only changed rows are written / re-embedded.
        self._persisted: Dict[str, Dict[str, Dict[str, Any]]] = {}

    # ================================================================== write-guard hooks
    def sanitize(self, text: str) -> str:
        """Redact sensitive data before anything is persisted. Identity by default."""
        return text or ""

    def is_sensitive(self, text: str) -> bool:
        """True when ``observe`` should refuse the text outright. Never by default."""
        return False

    # ================================================================== wiring
    def set_embedder(self, embedder: Any) -> None:
        self.vectors.set_embedder(embedder)

    def set_completion(self, complete: Optional[Complete]) -> None:
        self.summarizer.complete = complete

    def user_dir(self, user_id: str) -> Optional[Path]:
        return self.docs.user_dir(user_id)

    # ================================================================== per-user long-term memory
    def _for_user(self, user_id: str) -> AgentMemory:
        with self._lock:
            mem = self._cache.get(user_id)
            if mem is None:
                mem = AgentMemory(self.config)
                self._hydrate(user_id, mem)
                self._cache[user_id] = mem
            return mem

    _for_partner = _for_user

    def invalidate_user(self, user_id: str) -> None:
        with self._lock:
            self._cache.pop(user_id, None)
            self._persisted.pop(user_id, None)

    invalidate_partner = invalidate_user

    def _hydrate(self, user_id: str, mem: AgentMemory) -> None:
        state = self._persisted.setdefault(user_id, {"facts": {}, "items": {}})
        for r in self.repo.load_facts(user_id):
            fact = Fact(subject=str(r["subject"]), attribute=str(r["attribute"]), value=str(r["value"]),
                        t=float(r["valid_from"]), confidence=float(r["confidence"]), source=str(r["source"]),
                        support=int(r["support"]), status=str(r["status"]), valid_from=float(r["valid_from"]),
                        valid_to=float(r["valid_to"]) if r.get("valid_to") is not None else None,
                        superseded_by=r.get("superseded_by"), id=str(r["id"]))
            mem.facts.facts.append(fact)
            state["facts"][fact.id] = self._fact_sig(self._fact_row(user_id, fact))
        for r in self.repo.load_active_items(user_id):
            meta = json.loads(r.get("meta_json") or "{}")
            kind = str(r["kind"])
            item = MemoryItem(kind=kind, text=str(r["text"]), t=float(r["t"]),  # type: ignore[arg-type]
                              importance=float(r["importance"]), confidence=float(r["confidence"]),
                              scope="project", source="db", status=str(r["status"]), meta=meta, id=str(r["id"]))
            mem.retriever.add(item)
            state["items"][item.id] = {"sig": self._item_sig(item), "kind": item.kind}
            if "fact_id" in meta:
                mem._item_of_fact[str(meta["fact_id"])] = item.id
            if kind == "episodic":
                for ep in meta.get("episodes", []):
                    if isinstance(ep, dict):
                        mem.record_step(Episode(**ep))
            elif kind == "procedural" and isinstance(meta.get("procedure"), dict):
                mem.procedures.add(Procedure(**meta["procedure"]))
        self._restore_legacy_procedures(mem)
        # Facts without an index row (older data) must still be retrievable.
        for f in mem.facts.facts:
            if f.status == "active" and f.id not in mem._item_of_fact:
                mem._index_fact(f, 0.6)

    @staticmethod
    def _restore_legacy_procedures(mem: AgentMemory) -> None:
        """Procedural rows written before procedures were kept in meta: rebuild them from the
        hydrated episodes and re-attach each to its existing item id (no duplicate items)."""
        legacy = [i for i in mem.retriever.items.values()
                  if i.kind == "procedural" and "procedure" not in i.meta and i.id.startswith("proc-")]
        if not legacy:
            return
        for proc in consolidate(mem.episodes, min_support=mem.consolidate_min_support):
            marker = f"when `{proc.trigger}` fails with {proc.error},"
            match = next((i for i in legacy if marker in i.text), None)
            if match is None:
                continue
            proc.id = match.id[len("proc-"):]
            merged = mem.procedures.add(proc)
            match.meta["procedure"] = asdict(merged)

    @staticmethod
    def _fact_row(user_id: str, f: Fact) -> Dict[str, Any]:
        return {"id": f.id, "partner_id": user_id, "subject": f.subject, "attribute": f.attribute, "value": f.value,
                "confidence": f.confidence, "support": f.support, "status": f.status,
                "superseded_by": f.superseded_by, "valid_from": f.valid_from, "valid_to": f.valid_to,
                "source": f.source}

    @staticmethod
    def _fact_sig(row: Dict[str, Any]) -> str:
        return json.dumps({k: row.get(k) for k in ("value", "confidence", "support", "status", "superseded_by",
                                                   "valid_from", "valid_to")}, sort_keys=True, default=str)

    @staticmethod
    def _item_sig(item: MemoryItem) -> str:
        return json.dumps([item.kind, item.text, item.status, round(float(item.t), 3),
                           round(float(item.importance), 4), round(float(item.confidence), 4), item.meta],
                          sort_keys=True, default=str)

    def _write_item(self, user_id: str, mem: AgentMemory, item: MemoryItem) -> None:
        vec = mem.embedder.encode([item.text])[0].tolist()
        self.repo.upsert_item({"id": item.id, "partner_id": user_id, "kind": item.kind, "text": item.text,
                               "embedding_json": json.dumps(vec), "importance": item.importance,
                               "confidence": item.confidence, "t": item.t, "status": item.status,
                               "meta_json": json.dumps(item.meta, default=str)})
        self._persisted.setdefault(user_id, {"facts": {}, "items": {}})["items"][item.id] = {
            "sig": self._item_sig(item), "kind": item.kind}
        if item.status == "active":
            self.vectors.upsert(user_id, item.id, item.kind, item.text, importance=item.importance,
                                confidence=item.confidence, t=item.t, metadata=item.meta)

    def _persist_state(self, user_id: str, mem: AgentMemory) -> None:
        """Write changed facts/items, mirror them into the graph + vector index, retire removed items."""
        state = self._persisted.setdefault(user_id, {"facts": {}, "items": {}})
        for f in mem.facts.facts:
            row = self._fact_row(user_id, f)
            sig = self._fact_sig(row)
            if state["facts"].get(f.id) == sig:
                continue
            self.repo.upsert_fact(row)
            state["facts"][f.id] = sig
            if f.status == "active":
                self.graph.link_from_root(
                    user_id, relation=f.attribute, dst_id=f"fact:{f.attribute}:{f.value[:48].lower()}",
                    dst_kind="preference" if "prefer" in f.attribute.lower() else "topic",
                    dst_label=f"{f.subject}: {f.value}", weight_delta=max(0.5, float(f.support) * 0.4),
                    evidence=f"{f.subject} {f.attribute} {f.value}")
        for item in list(mem.retriever.items.values()):
            known = state["items"].get(item.id)
            if known is not None and known["sig"] == self._item_sig(item):
                continue
            self._write_item(user_id, mem, item)
        # Items dropped from the retriever (superseded/deleted facts, pruned duplicates).
        for item_id in [i for i in state["items"] if i not in mem.retriever.items]:
            info = state["items"].pop(item_id)
            self.repo.soft_delete_item(user_id, item_id)
            self.vectors.delete(user_id, item_id, tier=info.get("kind"))

    # ================================================================== turns & tiers
    def record_turn(self, user_id: str, conversation_id: str, user_text: str, reply_text: str,
                    *, title: str = "") -> None:
        """One chat turn -> STM, conversation digest, vector index, preference extraction, thread mirror."""
        u, r = self.sanitize(user_text), self.sanitize(reply_text)
        self.stm.add(user_id, conversation_id, "user", u)
        self.stm.add(user_id, conversation_id, "assistant", r[:1500])
        digest = self.conversations.record_turn(user_id, conversation_id, u, r, title=title)
        now = time.time()
        self.vectors.upsert(user_id, f"stm_{conversation_id}_{int(now * 1000)}", "stm",
                            f"User: {u[:800]}\nAssistant: {r[:800]}", importance=0.55, confidence=0.85, t=now,
                            metadata={"conversation_id": conversation_id})
        self.extract_preferences(user_id, u, source="chat")
        self.mirror_thread_snapshot(user_id, conversation_id=conversation_id,
                                    title=digest.get("title") or title, summary=digest.get("summary") or "",
                                    topics=digest.get("topics") or (), decisions=digest.get("decisions") or (),
                                    turns=int(digest.get("turns") or 0))

    def short_term_context(self, user_id: str, conversation_id: str) -> str:
        return self.stm.render(user_id, conversation_id)

    def forget_short_term(self, user_id: str, item_id: str) -> bool:
        return bool(self.stm.forget(user_id, item_id))

    def forget_conversation(self, user_id: str, conversation_id: str) -> bool:
        return bool(self.conversations.forget(user_id, conversation_id))

    def list_threads(self, user_id: str) -> Dict[str, Any]:
        return self.docs.read_json(user_id, self.threads_filename, {})

    def mirror_thread_snapshot(self, user_id: str, *, conversation_id: str, title: str, summary: str = "",
                               topics: Sequence[str] = (), decisions: Sequence[str] = (), turns: int = 0,
                               rolling_summary: Optional[str] = None) -> None:
        """Per-user thread index (``threads.json``) + summary vector + topic graph links."""
        now = time.time()
        with self._lock:
            threads: Dict[str, Any] = self.docs.read_json(user_id, self.threads_filename, {})
            prev = threads.get(conversation_id) or {}
            rolling = prev.get("rolling_summary", "") if rolling_summary is None else rolling_summary
            entry = {"conversation_id": conversation_id, "title": title, "summary": summary, "topics": list(topics),
                     "decisions": list(decisions), "turns": turns, "updated_at": now}
            if rolling:
                entry["rolling_summary"] = rolling
            threads[conversation_id] = entry
            self.docs.write_json(user_id, self.threads_filename, threads)
        best = rolling or summary
        if best:
            self.vectors.upsert(user_id, f"sum_{conversation_id}", "summary", f"Conversation '{title}' summary: {best}",
                                importance=0.75, confidence=0.9, t=now, metadata={"conversation_id": conversation_id})
        for topic in topics or ():
            clean_t = str(topic).strip()
            if clean_t:
                self.graph.link_from_root(user_id, relation="explored_in_thread", dst_id=f"topic:{clean_t.lower()}",
                                          dst_kind="topic", dst_label=clean_t, weight_delta=0.7,
                                          evidence=title[:120])

    def summarize_conversation(self, user_id: str, conversation_id: str, turns: Sequence[Dict[str, Any]], *,
                               title: str = "", previous_summary: str = "") -> Dict[str, Any]:
        """Summarize ``turns`` ({role, content}) with the summarizer and store it as the thread's rolling summary.

        Returns ``{"summary", "topics", "decisions", "source"}``; ``source`` is ``"llm"`` or ``"fallback"``.
        """
        clean = [{"role": str(t.get("role") or "user"), "content": self.sanitize(str(t.get("content") or t.get("text") or ""))}
                 for t in turns]
        res = self.summarizer.summarize(clean, previous_summary=self.sanitize(previous_summary), title=title)
        res["summary"] = self.sanitize(res["summary"])
        prev = self.list_threads(user_id).get(conversation_id) or {}
        self.mirror_thread_snapshot(user_id, conversation_id=conversation_id,
                                    title=prev.get("title") or title or "Conversation",
                                    summary=prev.get("summary") or "",
                                    topics=prev.get("topics") or res["topics"],
                                    decisions=prev.get("decisions") or res["decisions"],
                                    turns=int(prev.get("turns") or len(clean)), rolling_summary=res["summary"])
        return res

    # ================================================================== long-term writes
    def observe(self, user_id: str, text: str, *, source: str = "user", reject_pii: bool = True,
                record_unclassified_as_episode: bool = True) -> Dict[str, Any]:
        if not text or not text.strip():
            return {"stored": False, "reason": "empty"}
        if reject_pii and self.is_sensitive(text):
            return {"stored": False, "reason": "pii_blocked"}
        clean_text = self.sanitize(text)
        mem = self._for_user(user_id)
        mapped_source = "user" if source in ("partner", "user") else source
        now = time.time()
        rule_claims = mem.extract(clean_text, now, mapped_source)
        if not rule_claims and mapped_source == "user":
            self._schedule_llm_facts(user_id, clean_text, now)
        if not record_unclassified_as_episode and not rule_claims:
            return {"stored": False, "reason": "no_semantic_claims"}
        with self._lock:
            decision, ops = mem.observe(MemoryEvent(text=clean_text, t=now, source=mapped_source))  # type: ignore[arg-type]
            if not ops:
                return {"stored": False, "reason": decision.reason}
            self._persist_state(user_id, mem)
        mid = str(ops[0][1]) if ops else ""
        self.publish(user_id, "memory", memory_id=mid, memory_type="semantic", text=clean_text[:160])
        self.mirror_to_cognee(user_id, clean_text, memory_type="semantic", memory_id=mid)
        return {"stored": True, "ops": [(str(op), item_id) for op, item_id in ops], "reason": decision.reason}

    # ------------------------------------------------------------------ LLM fact extraction (background)
    _FACT_HINT = re.compile(r"\b(i|i'm|i've|my|me|we|our|prefer\w*|always|never|usually|every|remind|client|"
                            r"invest\w*|budget|goal|risk|salary|portfolio|born|married|retire\w*)\b", re.I)

    def _worth_llm_facts(self, text: str) -> bool:
        t = text.strip()
        return 20 <= len(t) <= 700 and not t.endswith("?") and bool(self._FACT_HINT.search(t))

    def _llm_text(self, prompt: str) -> str:
        complete = self.summarizer.complete
        if complete is None:
            return ""
        from Agents.Memory.Summaries.ConversationSummarizer import _text_of
        raw = _text_of(complete([{"role": "user", "content": prompt}]))
        return re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()

    def _schedule_llm_facts(self, user_id: str, text: str, t: float) -> None:
        """Queue a background LLM pass for a message the rules found no fact in. Never blocks the turn."""
        if not self.llm_facts or self.summarizer.complete is None or not self._worth_llm_facts(text):
            return
        key = f"{user_id}:{hash(text)}"
        now = time.time()
        with self._lock:
            if key in self._fact_seen or now - self._fact_last.get(user_id, 0.0) < self.fact_min_gap_s:
                return                                           # repeat, or this user just triggered one
            self._fact_seen[key] = now
            self._fact_last[user_id] = now
            if len(self._fact_seen) > 2000:
                for k in sorted(self._fact_seen, key=self._fact_seen.get)[:1000]:
                    self._fact_seen.pop(k, None)
            if self._fact_pool is None:
                from concurrent.futures import ThreadPoolExecutor
                self._fact_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="memory-facts")
        self._fact_pool.submit(self.extract_facts_llm, user_id, text, t)

    def extract_facts_llm(self, user_id: str, text: str, t: Optional[float] = None) -> List[Tuple[str, str]]:
        """Run the LLM extractor on one message and store the confident claims. Returns [(op, fact_id)]."""
        from Agents.Memory.Semantic.Extraction import LLMFactExtractor
        t = t or time.time()
        try:
            claims = LLMFactExtractor(self._llm_text)(text, t, "llm")
        except Exception as exc:
            logger.debug("LLM fact extraction failed: %s", exc)
            return []
        claims = [c for c in claims if c.confidence >= 0.6][:6]
        if not claims:
            return []
        out: List[Tuple[str, str]] = []
        with self._lock:
            mem = self._for_user(user_id)
            for c in claims:
                op, fact = mem.facts.apply(c)
                out.append((str(op), mem._sync(op, fact, 0.7)))
            self._persist_state(user_id, mem)
        self.publish(user_id, "memory", memory_type="semantic", text=f"{len(out)} fact(s) learned")
        return out

    def record_episode(self, user_id: str, summary_text: str, *, importance: float = 0.65,
                       conversation_id: Optional[str] = None, rag_status: Optional[str] = None,
                       meta: Optional[Dict[str, Any]] = None) -> str:
        """Store one episodic memory (e.g. request + answer of a turn); returns the item id."""
        mem = self._for_user(user_id)
        extra = {"conversation_id": conversation_id, "rag_status": rag_status, **(meta or {})}
        item = MemoryItem(kind="episodic", text=self.sanitize(summary_text)[:500], t=time.time(),
                          importance=importance, confidence=0.85, scope="project", source="copilot",
                          meta={k: v for k, v in extra.items() if v is not None})
        with self._lock:
            mem.retriever.add(item)
            self._write_item(user_id, mem, item)
        self.publish(user_id, "memory", memory_id=item.id, memory_type="episodic", text=item.text[:160])
        self.mirror_to_cognee(user_id, item.text, memory_type="episodic", memory_id=item.id)
        return item.id

    record_consultation_episode = record_episode

    def record_tool_session(self, user_id: str, task_id: str, conversation_id: str,
                            tool_calls: List[Dict[str, Any]]) -> Dict[str, int]:
        """Record a tool trajectory as episodes and consolidate repeated failure->recovery into procedures."""
        mem = self._for_user(user_id)
        now = time.time()
        recorded = 0
        with self._lock:
            for index, call in enumerate(tool_calls):
                action = self.sanitize(str(call.get("tool") or call.get("name") or "tool")).strip()[:100]
                if not action:
                    continue
                failed = str(call.get("status") or "").lower() in {"error", "failed"}
                signature = error_signature(str(call.get("output") or "")) or "ToolError"
                mem.record_step(Episode(state=self.step_state, action=action,
                                        observation=f"Error: {signature}" if failed else "completed",
                                        reward=-1.0 if failed else 1.0, t=now + index / 1000, task=task_id,
                                        session=int(now), entity=conversation_id))
                recorded += 1
            new_procedures: List[Procedure] = []
            if recorded:
                mem.end_task(task_id)
                new_procedures = mem.end_session()
                self._persist_state(user_id, mem)
        return {"steps_recorded": recorded, "new_procedures": len(new_procedures)}

    def delete_item(self, user_id: str, item_id: str) -> bool:
        deleted = self.repo.soft_delete_item(user_id, item_id)
        if deleted:
            self.vectors.delete(user_id, item_id)
            self.invalidate_user(user_id)
            self.publish(user_id, "forgotten", memory_id=item_id)
        return deleted

    def delete_fact(self, user_id: str, fact_id: str) -> bool:
        deleted = self.repo.soft_delete_fact(user_id, fact_id)
        if deleted:
            self.invalidate_user(user_id)
            self.publish(user_id, "forgotten", memory_id=fact_id)
        return deleted

    def forget_all(self, user_id: str) -> Dict[str, Any]:
        """Erase this user's memory everywhere: local tiers, vectors, graph docs, Cognee dataset."""
        removed = 0
        for item in list(self.repo.load_active_items(user_id) or []):
            iid = str(item["id"] if isinstance(item, dict) else getattr(item, "id", ""))
            if iid and self.repo.soft_delete_item(user_id, iid):
                self.vectors.delete(user_id, iid)
                removed += 1
        for fact in list(self.repo.load_facts(user_id) or []):
            fid = str(fact["id"] if isinstance(fact, dict) else getattr(fact, "id", ""))
            if fid and self.repo.soft_delete_fact(user_id, fid):
                removed += 1
        for store in (self.vectors, self.docs):
            fn = getattr(store, "delete_user", None)
            if callable(fn):
                try:
                    fn(user_id)
                except Exception:
                    pass
        with self._lock:
            self._cache.pop(user_id, None)
            self._persisted.pop(user_id, None)
        cognee_cleared = bool(self.cognee_runtime and self.cognee_runtime.forget_user(user_id))
        self.invalidate_user(user_id)
        self.publish(user_id, "graph_updated", reason="forget_all")
        return {"removed": removed, "cognee_cleared": cognee_cleared}

    # ================================================================== retrieval
    def retrieve(self, user_id: str, query: str, k: int = 4) -> List[Dict[str, Any]]:
        mem = self._for_user(user_id)
        with self._lock:
            hits = mem.retriever.search(query, time.time(), k=k, mmr_lambda=0.7)
            return [{"id": h.item.id, "kind": h.item.kind, "text": h.item.text, "score": round(h.score, 4),
                     "recency": round(h.recency, 4), "importance": round(h.importance, 4)} for h in hits]

    def retrieve_all_tiers(self, user_id: str, query: str, k: int = 4) -> List[Dict[str, Any]]:
        """Long-term hits + vector hits across all tiers + matching conversation digests (deduplicated)."""
        out = self.retrieve(user_id, query, k=k * 2)
        seen = {str(x.get("text") or "")[:120] for x in out}
        for vh in self.vectors.search(user_id, query, k=max(6, k * 2)):
            sig = str(vh.get("text") or "")[:120]
            if sig not in seen:
                seen.add(sig)
                out.append(vh)
        for c in self.conversations.search(user_id, query, k=2):
            text = f"Conversation '{c['title']}': {c['summary'][-600:]}"
            if c["decisions"]:
                text += " Decisions: " + "; ".join(c["decisions"][-3:])
            if text[:120] not in seen:
                seen.add(text[:120])
                out.append({"id": c["conversation_id"], "kind": "conversation", "text": text, "score": 0.0,
                            "recency": c["last_t"], "importance": 0.5})
        out = self._rerank(query, out)
        # Cognee graph memory (entities + relations across everything this user ever told the agent).
        # Bounded wait so a turn is never slowed by more than ~3 s; skipped while Cognee is still loading.
        rt = self.cognee_runtime
        if rt is not None and query and query.strip():
            from Agents.Memory.CogneeBridge import cognee_texts

            for i, hit in enumerate(cognee_texts(rt.recall(user_id, query, top_k=k, timeout=3.0), limit=k)):
                if hit["text"][:120] not in seen:
                    seen.add(hit["text"][:120])
                    out.append({"id": f"cognee_{i}", "kind": "graph", "text": hit["text"], "score": 0.0,
                                "recency": 0.0, "importance": 0.7, "source": "cognee"})
        self.publish(user_id, "recalled", query=query[:120], hits=len(out))
        return out[: max(k * 2, 8)]

    @staticmethod
    def _stem(w: str) -> str:
        for suf in ("ing", "ed", "es", "s"):
            if len(w) > len(suf) + 3 and w.endswith(suf):
                return w[: -len(suf)]
        return w

    def _rerank(self, query: str, hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Fuse the embedding order with exact-term evidence. The built-in embedder is a hashing one, so rare
        shared words (names, fund types) are the strongest signal it cannot see; IDF over the candidates weighs them."""
        import math
        stop = {"the", "a", "an", "of", "to", "in", "on", "for", "is", "are", "was", "does", "do", "what", "which",
                "who", "when", "how", "and", "or", "with", "has", "have", "had", "his", "her", "their", "about"}

        def tok(t: str) -> set:
            return {self._stem(w) for w in re.findall(r"[a-z0-9]{2,}", (t or "").lower()) if w not in stop}

        q = tok(query)
        if not q or len(hits) < 2:
            return hits
        docs = [tok(str(h.get("text") or "")) for h in hits]
        n = len(docs)
        df = {w: sum(w in d for d in docs) for w in q}
        idf = {w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) for w in q}
        total = sum(idf.values()) or 1.0
        lex = [sum(idf[w] for w in q & d) / total for d in docs]
        scored = sorted(range(n), key=lambda i: -(0.75 * lex[i] + 0.25 * (1.0 / (i + 1))))
        return [hits[i] for i in scored]

    def search_vector_memory(self, user_id: str, query: str, *, tiers: Optional[List[str]] = None,
                             k: int = 8) -> List[Dict[str, Any]]:
        return self.vectors.search(user_id, query, tiers=tiers, k=k)

    def upsert_memory_vector(self, *, partner_id: str, doc_id: str, tier: str, text: str, importance: float = 0.6,
                             confidence: float = 0.85, t: Optional[float] = None,
                             metadata: Optional[Dict[str, Any]] = None) -> None:
        self.vectors.upsert(partner_id, doc_id, tier, self.sanitize(text), importance=importance,
                            confidence=confidence, t=t, metadata=metadata)

    def delete_memory_vector(self, user_id: str, doc_id: str, tier: Optional[str] = None) -> None:
        self.vectors.delete(user_id, doc_id, tier=tier)

    # ================================================================== cognee + live events
    def attach_cognee(self, runtime: Any) -> None:
        """Use an in-process CogneeRuntime as the graph memory engine (shares this engine's event bus)."""
        runtime.events = self.events
        self.cognee_runtime = runtime

    def mirror_to_cognee(self, user_id: str, text: str, *, memory_type: str, memory_id: str) -> bool:
        rt = self.cognee_runtime
        if rt is None or not text or not text.strip() or memory_type in ("working", "short_term"):
            return False
        try:
            return bool(rt.remember_async(user_id, self.sanitize(text)[:4000], memory_type=memory_type,
                                          memory_id=memory_id))
        except Exception:
            return False

    def publish(self, user_id: str, event_type: str, **data: Any) -> None:
        try:
            self.events.publish(user_id, event_type, **data)
        except Exception:
            pass

    # ================================================================== graph
    def _index_graph_edge(self, user_id: str, e: Dict[str, Any]) -> None:
        self.publish(user_id, "edge", source=e["src_id"], source_label=e["src_label"], source_kind=e.get("src_kind", ""),
                     target=e["dst_id"], target_label=e["dst_label"], target_kind=e.get("dst_kind", ""),
                     relation=e["relation"], weight=e.get("weight_delta", 1))
        self.vectors.upsert(
            user_id, f"{safe_id(e['src_id'])}__{e['relation']}__{safe_id(e['dst_id'])}", "graph_edge",
            f"Memory relation: {e['src_label']} --[{e['relation']}]--> {e['dst_label']}. {e['evidence']}".strip(),
            importance=min(0.95, 0.5 + float(e["weight_delta"]) * 0.1), confidence=0.9, t=e["t"],
            metadata={"relation": e["relation"], "target": e["dst_label"]})

    def link_graph(self, user_id: str, **kw: Any) -> None:
        self.graph.link(user_id, **kw)

    def get_memory_graph(self, user_id: str) -> Dict[str, Any]:
        return self.graph.snapshot(user_id)

    # ================================================================== preferences & HITL
    def learn_preference(self, user_id: str, *, key: str, value: str, source: str = "chat", confidence: float = 0.85,
                         evidence: str = "") -> Dict[str, Any]:
        evidence = self.sanitize(evidence)
        rec = self.preferences.learn(user_id, key=key, value=self.sanitize(value), source=source,
                                     confidence=confidence, evidence=evidence)
        if not rec:
            return {}
        k, v = rec["key"], rec["value"]
        self.vectors.upsert(user_id, rec["id"], "preference", f"User preference ({k}): {v}. Evidence: {evidence}".strip(),
                            importance=0.9, confidence=float(rec["confidence"]), t=rec["updated_at"],
                            metadata={"pref_key": k, "pref_value": v, "source": source})
        self.graph.link_from_root(user_id, relation="prefers", dst_id=f"pref:{k}:{v.lower()[:40]}",
                                  dst_kind="preference", dst_label=f"{k}: {v}",
                                  weight_delta=1.4 if source == "hitl" else 0.9,
                                  evidence=evidence or f"Learned from {source}")
        return rec

    def list_preferences(self, user_id: str) -> List[Dict[str, Any]]:
        return self.preferences.list(user_id)

    def delete_preference(self, user_id: str, pref_id: str) -> bool:
        if not self.preferences.delete(user_id, pref_id):
            return False
        self.vectors.delete(user_id, pref_id, tier="preference")
        return True

    def extract_preferences(self, user_id: str, text: str, *, source: str = "chat") -> List[Dict[str, Any]]:
        return [self.learn_preference(user_id, key=k, value=v, source=source, evidence=(text or "")[:160])
                for k, v in self.preferences.extract(text)]

    extract_preferences_from_text = extract_preferences

    def list_hitl(self, user_id: str, conversation_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.hitl.list(user_id, conversation_id=conversation_id)

    def record_hitl(self, user_id: str, *, interaction_id: str, question: str, answer: str,
                    conversation_id: str = "", kind: str = "question", mode: str = "input",
                    options: Sequence[str] = (), preference_key: str = "") -> Dict[str, Any]:
        """Store a clarification Q&A, index it, and learn the answer as a preference."""
        question, answer = self.sanitize(question), self.sanitize(str(answer))
        entry = self.hitl.record(user_id, interaction_id=interaction_id, question=question, answer=answer,
                                 conversation_id=conversation_id, kind=kind, mode=mode, options=options,
                                 preference_key=preference_key)
        self.vectors.upsert(user_id, entry["id"], "hitl_qa", f"HITL Clarification ({mode}): Q: {question} | User Answer: {answer}",
                            importance=0.92, confidence=0.95, t=entry["ts"],
                            metadata={"conversation_id": conversation_id, "preference_key": preference_key})
        inferred_key = preference_key.strip() or "hitl_preference"
        if answer.strip() and answer.lower() not in ("approved", "rejected", "true", "false"):
            self.learn_preference(user_id, key=inferred_key, value=answer.strip(), source="hitl", confidence=0.94,
                                  evidence=question[:160])
        elif preference_key.strip():
            self.learn_preference(user_id, key=preference_key.strip(), value=f"{question[:80]} -> {answer}",
                                  source="hitl", confidence=0.9, evidence=question[:160])
        self.extract_preferences(user_id, f"{question} {answer}", source="hitl")
        self.graph.link_from_root(user_id, relation="clarified_via_hitl", dst_id=f"hitl:{inferred_key}",
                                  dst_kind="hitl", dst_label=f"{inferred_key}: {answer[:60]}", weight_delta=1.3,
                                  evidence=question[:160])
        return entry

    # ================================================================== recommendations
    def recommend_next(self, user_id: str, *, query_hint: str = "", datasets: Sequence[Dict[str, Any]] = (),
                       partner_products: Sequence[str] = (), limit: int = 5) -> List[Dict[str, Any]]:
        recs = self.recommender.recommend(
            preferences=self.list_preferences(user_id), graph=self.get_memory_graph(user_id),
            hitl=self.list_hitl(user_id), threads=self.list_threads(user_id).values(),
            memory_hits=self.vectors.search(user_id, query_hint or "focus preferences workflow goals",
                                            tiers=RECOMMENDATION_TIERS, k=8),
            datasets=datasets, products=partner_products, limit=limit)
        self.docs.write_json(user_id, self.recommendations_filename,
                             {"generated_at": time.time(), "recommendations": recs})
        return recs

    # ================================================================== inspection
    def inspect(self, user_id: str) -> Dict[str, Any]:
        facts = [r for r in self.repo.load_facts(user_id) if str(r.get("status", "active")) == "active"]
        items = self.repo.load_active_items(user_id)

        def _rows(kind: str) -> List[Dict[str, Any]]:
            return [{"id": str(i["id"]), "text": str(i["text"]), "t": float(i["t"]), "importance": float(i["importance"])}
                    for i in items if str(i["kind"]) == kind]

        return {
            "partner_id": user_id,
            "facts": [{"id": str(f["id"]), "subject": str(f["subject"]), "attribute": str(f["attribute"]),
                       "value": str(f["value"]), "confidence": float(f["confidence"]), "support": int(f["support"]),
                       "source": str(f["source"]), "valid_from": float(f["valid_from"])} for f in facts],
            "episodic": _rows("episodic"),
            "procedural": _rows("procedural"),
            "semantic": _rows("semantic"),
            "counts": {"facts": len(facts), "total_items": len(items),
                       "episodic": sum(1 for i in items if str(i["kind"]) == "episodic"),
                       "procedural": sum(1 for i in items if str(i["kind"]) == "procedural"),
                       "semantic": sum(1 for i in items if str(i["kind"]) == "semantic")},
        }

    inspect_partner_memory = inspect

    def overview(self, user_id: str, *, conversations: Optional[List[Dict[str, Any]]] = None,
                 recent_messages: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Every memory type, separated: short_term, long_term (facts/semantic/episodic/procedural), conversations."""
        ltm = self.inspect(user_id)
        mem = self._for_user(user_id)
        with self._lock:
            notes = list(mem.session_notes)
        stm = self.stm.recent(user_id)
        digests = self.conversations.list(user_id)
        known = {c["conversation_id"] for c in digests}
        # Threads that predate conversation memory still show up, with their stored summary.
        digests += [{"conversation_id": c["id"], "title": c.get("title") or "", "summary": c.get("summary") or "",
                     "topics": [], "decisions": [], "turns": 0, "first_t": 0.0,
                     "last_t": float(c.get("last_active_at") or 0)}
                    for c in (conversations or []) if c.get("id") not in known]
        prosp_pending = self.prospective.list_all(user_id)
        working_ctx = {
            "session_notes": notes,
            "active_topics": list({t for d in digests[:5] for t in (d.get("topics") or [])}),
            "pending_prospective": len([p for p in prosp_pending if p.get("status") == "pending"]),
        }
        return {
            "partner_id": user_id,
            "working": working_ctx,
            "short_term": {"items": stm, "session_notes": notes, "recent_messages": recent_messages or [],
                           "ttl_hours": round(self.stm.ttl_s / 3600, 1)},
            "long_term": {"facts": ltm["facts"], "semantic": ltm["semantic"],
                          "episodic": sorted(ltm["episodic"], key=lambda x: -x["t"]), "procedural": ltm["procedural"]},
            "prospective": prosp_pending,
            "conversations": digests,
            "cognee": self.cognee.status(user_id),
            "counts": {
                **ltm["counts"],
                "short_term": len(stm) + len(notes),
                "conversations": len(digests),
                "prospective": len([p for p in prosp_pending if p.get("status") == "pending"]),
                "working": len(notes),
            },
        }

    # ================================================================== Cognee 7-tier lifecycle
    def remember(self, user_id: str, text: str, **kwargs: Any) -> Dict[str, Any]:
        return self.cognee.remember(user_id, text, **kwargs)

    def recall(self, user_id: str, query: str, **kwargs: Any) -> Dict[str, Any]:
        return self.cognee.recall(user_id, query, **kwargs)

    def improve(self, user_id: str, analytics_repo: Any = None) -> Dict[str, Any]:
        return self.cognee.improve(user_id, analytics_repo=analytics_repo)

    def forget(self, user_id: str, memory_id: str, **kwargs: Any) -> Dict[str, Any]:
        return self.cognee.forget(user_id, memory_id, **kwargs)

    # ================================================================== dreaming
    def _request_part(self, text: str) -> str:
        low = (text or "").lower()
        for marker in self.request_markers:
            if marker in low:
                low = low.split(marker, 1)[0]
        return low

    def dream_consolidate(self, user_id: str, analytics_repo: Any = None) -> Dict[str, Any]:
        """Sleep-time consolidation: topics -> focus fact, baseline signal, duplicate pruning, procedures."""
        now = time.time()
        mem = self._for_user(user_id)
        episodes = [i for i in self.repo.load_active_items(user_id) if str(i["kind"]) == "episodic"]
        topics: Dict[str, int] = {}
        for ep in episodes:
            txt = self._request_part(str(ep.get("text") or ""))
            for tag, kws in self.topic_keywords.items():
                if any(kw in txt for kw in kws):
                    topics[tag] = topics.get(tag, 0) + 1

        signals: List[str] = []
        warnings: List[str] = []
        pruned = 0
        with self._lock:
            if topics:
                top_focus = ", ".join(k for k, _ in sorted(topics.items(), key=lambda kv: -kv[1])[:3])
                mem.observe(MemoryEvent(text=self.focus_template.format(focus=top_focus), t=now, source="consolidation"))
                signals.append(f"primary_focus={top_focus}")
            if analytics_repo is not None and self.baseline_provider is not None:
                try:
                    baseline = self.baseline_provider(user_id, analytics_repo)
                    if baseline:
                        mem.observe(MemoryEvent(text=self.sanitize(baseline[0]), t=now, source="consolidation"))
                        signals.append(baseline[1])
                except Exception as exc:
                    logger.warning("Memory dreaming could not refresh the baseline signal", exc_info=True)
                    warnings.append(f"analytics_baseline_unavailable:{type(exc).__name__}")
            # Exact-duplicate episodes (newest kept). Trajectory items are kept: procedures are built from them.
            seen_norm: set[str] = set()
            for ep in sorted(episodes, key=lambda x: float(x.get("t", 0.0)), reverse=True):
                if "\"episodes\"" in str(ep.get("meta_json") or ""):
                    continue
                norm = re.sub(r"\s+", " ", str(ep.get("text") or "").strip().lower())[:120]
                if norm in seen_norm:
                    mem.retriever.remove(str(ep["id"]))
                    if self.repo.soft_delete_item(user_id, str(ep["id"])):
                        pruned += 1
                else:
                    seen_norm.add(norm)
            new_procedures = mem.end_session()
            self._persist_state(user_id, mem)

        res = {"dreamed": True, "partner_id": user_id, "episodes_reviewed": len(episodes), "episodes_pruned": pruned,
               "consolidated_signals": signals, "topics_detected": topics,
               "procedural_insights_created": len(new_procedures), "warnings": warnings}
        self._record_dream(user_id, res)
        return res

    def _record_dream(self, user_id: str, res: Dict[str, Any]) -> None:
        now = time.time()
        self.docs.append_jsonl(user_id, self.dreams_filename, {"ts": now, **res})
        signals = res.get("consolidated_signals") or []
        topics = res.get("topics_detected") or {}
        self.vectors.upsert(user_id, f"dream_{int(now)}", "dream",
                            f"Dream consolidation ({res.get('episodes_reviewed', 0)} episodes reviewed): "
                            f"Signals={'; '.join(signals) or 'none'}. Top topics={', '.join(topics.keys()) or 'general'}.",
                            importance=0.88, confidence=0.9, t=now,
                            metadata={"episodes_reviewed": int(res.get("episodes_reviewed", 0))})
        for tag, count in topics.items():
            self.graph.link_from_root(user_id, relation="consolidated_by_dream", dst_id=f"topic:{str(tag).lower()}",
                                      dst_kind="dream", dst_label=str(tag), weight_delta=min(2.0, 0.4 * int(count or 1)),
                                      evidence="Consolidated during sleep-time dream cycle")
