from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from Agents.ContextMgmt.Budgeter import Block, ContextBudgeter, Packed
from Agents.Memory.Consolidation.Consolidator import (consolidate, error_signature,
                                                          find_recoveries)
from Agents.Memory.Episodic.EpisodicStore import EpisodicStore
from Agents.Memory.MemoryConfig import MemoryConfig
from Agents.Memory.Procedural.Procedure import Procedure
from Agents.Memory.Procedural.ProcedureStore import ProcedureStore
from Agents.Memory.Records.Episode import Episode
from Agents.Memory.Records.Ids import skip_ids_in
from Agents.Memory.Records.MemoryItem import MemoryItem
from Agents.Memory.Retrieval.Hybrid import HybridRetriever, Scored
from Agents.Memory.Semantic.Claims import Op
from Agents.Memory.Semantic.Extraction import RuleFactExtractor
from Agents.Memory.Semantic.Fact import Fact
from Agents.Memory.Semantic.FactStore import FactStore
from Agents.Memory.Working.TaskState import TaskState
from Agents.Memory.Writing.Writer import MemoryEvent, MemoryWriter, WriteDecision


class AgentMemory:
    def __init__(self, config: MemoryConfig | None = None, embedder=None,
                 weights=None, vector_index: str | Path | None = None,
                 session_id: str | None = None, agent_id: str | None = None) -> None:
        overrides = {k: v for k, v in
                     (("session_id", session_id), ("agent_id", agent_id))
                     if v}
        if overrides:
            import dataclasses
            config = dataclasses.replace(config or MemoryConfig(), **overrides)
        self.config = config or MemoryConfig()
        self.embedder = embedder or self.config.make_embedder()
        vpath = vector_index or self.config.vector_store_path or None
        self.vector_index_dir = Path(vpath) if vpath else None
        self.writer = MemoryWriter(
            self.embedder,
            threshold=self.config.writer_threshold,
            min_novelty=self.config.writer_min_novelty,
            min_confidence=self.config.writer_min_confidence)
        self.extract = RuleFactExtractor()
        self.facts = FactStore()
        self.episodes = EpisodicStore()
        self.procedures = ProcedureStore()
        index = None
        if self.config.vector_store == "chroma" and self.vector_index_dir is not None:
            from Agents.Memory.Index.PersistentIndex import PersistentTensorIndex
            index = PersistentTensorIndex.create(
                self.embedder.dim, self.vector_index_dir,
                namespace=self.config.vector_namespace,
                agent_id=self.config.agent_id,
                session_id=self.config.session_id)
        self.retriever = HybridRetriever(
            self.embedder, weights or self.config.hybrid,
            index=index, agent_id=self.config.agent_id,
            session_id=self.config.session_id)
        if index is not None:
            self.retriever.hydrate_items()
        self.budgeter = ContextBudgeter()
        self.working: TaskState | None = None
        self.session_notes: list[str] = []
        self.use_writer = self.config.use_writer
        self.supersede = self.config.supersede
        self.consolidate_min_support = self.config.consolidate_min_support
        self.scope_gate = self.config.scope_gate
        self._item_of_fact: dict[str, str] = {}
        self._written: list[str] = []

    def observe(self, event: MemoryEvent) -> tuple[WriteDecision, list[tuple[Op | str, str]]]:
        claims = self.extract(event.text, event.t, event.source)
        edits = any(self.facts.decide(c) in (Op.SUPERSEDE, Op.DELETE) for c in claims)
        decision = self.writer.should_store(event, edits_memory=edits)
        if self.scope_gate and decision.scores.scope == "session":
            self.session_notes.append(event.text)
            return decision, []
        if self.use_writer and not decision.store and not claims:
            return decision, []
        ops: list[tuple[Op | str, str]] = []
        for claim in claims:
            if not self.supersede and claim.kind == "assert":
                fact = Fact(claim.subject, claim.attribute, claim.value or "", claim.t,
                            claim.confidence, valid_from=claim.t)
                self.facts.facts.append(fact)
                ops.append((Op.ADD, self._index_fact(fact, decision.scores.importance)))
                continue
            op, fact = self.facts.apply(claim)
            ops.append((op, self._sync(op, fact, decision.scores.importance)))
        if not claims:
            item = MemoryItem("episodic", event.text, event.t, decision.scores.importance,
                              decision.scores.confidence, decision.scores.scope, event.source)
            self.retriever.add(item)
            ops.append(("NOTE", item.id))
        self.writer.remember(event.text)
        self._written.append(event.text)
        return decision, ops

    def _index_fact(self, fact: Fact, importance: float) -> str:
        item = MemoryItem("semantic", fact.text(), fact.t, importance, fact.confidence,
                          "project", fact.source, meta={"fact_id": fact.id})
        self.retriever.add(item)
        self._item_of_fact[fact.id] = item.id
        return item.id

    def _sync(self, op: Op, fact: Fact | None, importance: float) -> str:
        if fact is None:
            return ""
        if op is Op.ADD:
            return self._index_fact(fact, importance)
        if op is Op.SUPERSEDE:
            old = next((f for f in self.facts.facts if f.superseded_by == fact.id), None)
            if old is not None:
                self.retriever.remove(self._item_of_fact.pop(old.id, ""))
            return self._index_fact(fact, importance)
        if op is Op.DELETE:
            item_id = self._item_of_fact.pop(fact.id, "")
            self.retriever.remove(item_id)
            return item_id
        if op is Op.UPDATE:
            item = self.retriever.items.get(self._item_of_fact.get(fact.id, ""))
            if item is None:  # fact was loaded without an index entry: index it now
                return self._index_fact(fact, importance)
            item.t, item.confidence = fact.t, fact.confidence
            refresh = getattr(self.retriever.index, "refresh_payload", None)
            if refresh is not None:
                refresh(item.id, asdict(item))
            return item.id
        return ""

    def record_step(self, episode: Episode) -> None:
        self.episodes.add(episode)

    def end_task(self, task: str) -> MemoryItem | None:
        steps = self.episodes.trajectory(task)
        if not steps:
            return None
        trace = "; ".join(f"`{e.action}` -> {error_signature(e.observation) or 'ok'}"
                          for e in steps)
        reward = steps[-1].reward
        fixed = bool(find_recoveries(steps))
        from dataclasses import asdict

        # Keep the trajectory with the item so persisted memories can rebuild episodes after a
        # restart; consolidation into procedures needs episodes from several sessions.
        item = MemoryItem("episodic",
                          f"episode {task} (session {steps[0].session}): {trace}",
                          steps[-1].t, importance=0.9 if fixed else 0.4, source="agent",
                          meta={"task": task, "entity": steps[0].entity, "reward": reward,
                                "episodes": [asdict(e) for e in steps[-40:]]})
        self.retriever.add(item)
        return item

    def end_session(self) -> list[Procedure]:
        self.session_notes.clear()
        new = []
        for proc in consolidate(self.episodes,
                                min_support=self.consolidate_min_support):
            known = self.procedures.lookup(proc.trigger, proc.error)
            merged = self.procedures.add(proc)
            item_id = f"proc-{merged.id}"
            self.retriever.remove(item_id)
            # The procedure rides along in meta so persisted memories can restore it.
            self.retriever.add(MemoryItem(
                "procedural", merged.text(), max(e.t for e in self.episodes),
                importance=1.0, source="consolidation", id=item_id,
                meta={"procedure": asdict(merged)}))
            if known is None:
                new.append(merged)
        return new

    def retrieve(self, query: str, now: float, k: int = 5) -> list[Scored]:
        return self.retriever.search(query, now, k)

    def build_context(self, instructions: str, request: str, now: float, budget: int,
                      recent_events: list[str] = (), observation: str | None = None,
                      k: int = 8, query: str | None = None) -> Packed:
        blocks = [Block("instructions", instructions, required=True, compressible=False,
                        id="instructions")]
        if self.working is not None:
            blocks.append(Block("task", self.working.render(), required=True, id="task"))
        for i, note in enumerate(self.session_notes):
            blocks.append(Block("task", f"today only: {note}", value=1.0, order=1 + i,
                                id=f"note{i}"))
        blocks += self.memory_blocks(query or request, now, k)
        n = len(recent_events)
        for i, ev in enumerate(recent_events):
            blocks.append(Block("events", ev, value=0.3 + 0.7 * (i + 1) / n, order=i,
                                id=f"ev{i}"))
        if observation:
            blocks.append(Block("observation", observation, value=0.9, id="obs"))
        blocks.append(Block("request", request, required=True, compressible=False,
                            id="request"))
        return self.budgeter.pack(blocks, budget)

    def memory_blocks(self, query: str, now: float, k: int = 8) -> list[Block]:
        return [Block("memory", f"- {hit.item.text}", value=hit.score, order=rank,
                      id=hit.item.id)
                for rank, hit in enumerate(self.retrieve(query, now, k))]

    def _json_item_visible(self, it: dict) -> bool:
        """Same agent/session visibility rules as the vector index hydrate."""
        pmeta = it.get("meta") or {}
        rec_agent = str(pmeta.get("agent_id") or "base")
        if self.config.agent_id != "base" and rec_agent not in (
                self.config.agent_id, "shared"):
            return False
        if it.get("scope") == "session":
            rec_session = str(pmeta.get("session_id") or "")
            if rec_session and rec_session != self.config.session_id:
                return False
        return True

    def save(self, path: str | Path) -> None:
        state = {
            "facts": json.loads(self.facts.to_json()),
            "episodes": [asdict(e) for e in self.episodes],
            "procedures": [asdict(p) for p in self.procedures.procedures],
            "items": [asdict(it) for it in self.retriever.items.values()],
            "item_of_fact": self._item_of_fact,
            "written": self._written,
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(state, sort_keys=True))

    @classmethod
    def load(cls, path: str | Path, config: MemoryConfig | None = None,
             embedder=None, vector_index: str | Path | None = None,
             session_id: str | None = None, agent_id: str | None = None
             ) -> "AgentMemory":
        state = json.loads(Path(path).read_text())
        cfg = config or MemoryConfig()
        idx = vector_index or cfg.vector_store_path or str(
            Path(path).resolve().parent / "vector_index")
        mem = cls(cfg, embedder, vector_index=idx, session_id=session_id,
                  agent_id=agent_id)
        skip_ids_in(x["id"] for key in ("episodes", "procedures", "items")
                    for x in state[key])
        mem.facts = FactStore.from_json(json.dumps(state["facts"]))
        skip_ids_in(f.id for f in mem.facts.facts)
        for e in state["episodes"]:
            mem.episodes.add(Episode(**e))
        mem.procedures.procedures = [Procedure(**p) for p in state["procedures"]]
        for it in state["items"]:
            if it.get("id") in mem.retriever.items:
                continue
            if not mem._json_item_visible(it):
                continue
            mem.retriever.add(MemoryItem(**it))
        for text in state["written"]:
            mem.writer.remember(text)
        mem._written = list(state["written"])
        mem._item_of_fact = state["item_of_fact"]
        return mem
