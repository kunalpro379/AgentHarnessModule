"""Semantic memory graph per user: weighted nodes (facts, preferences, topics, ...) and relations.

Stored as one JSON document per user (default ``memory_graph.json``)::

    {"nodes": [{"id", "kind", "label", "weight", "updated_at"}],
     "edges": [{"source", "target", "relation", "weight", "evidence", "updated_at"}],
     "updated_at": ts}

Every user graph has a root node ``user:self``. ``on_link`` lets the owner (the memory engine)
index each relation in its vector store.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional

import networkx as nx

from Agents.Memory.Stores.UserFiles import UserDocumentStore

ROOT_ID = "user:self"
LinkHook = Callable[[str, Dict[str, Any]], None]


class MemoryGraph:
    def __init__(self, docs: UserDocumentStore, *, filename: str = "memory_graph.json",
                 root_label: str = "User", on_link: Optional[LinkHook] = None) -> None:
        self.docs = docs
        self.filename = filename
        self.root_label = root_label
        self.on_link = on_link
        self._lock = threading.RLock()

    def load(self, owner: str) -> nx.DiGraph:
        raw = self.docs.read_json(owner, self.filename, {"nodes": [], "edges": []})
        g = nx.DiGraph()
        g.add_node(ROOT_ID, kind="user", label=self.root_label, weight=1.0, updated_at=time.time())
        for n in raw.get("nodes") or []:
            if isinstance(n, dict) and n.get("id"):
                g.add_node(n["id"], **{k: v for k, v in n.items() if k != "id"})
        for e in raw.get("edges") or []:
            if isinstance(e, dict) and e.get("source") and e.get("target"):
                g.add_edge(e["source"], e["target"], **{k: v for k, v in e.items() if k not in ("source", "target")})
        return g

    def save(self, owner: str, g: nx.DiGraph) -> None:
        nodes = [{"id": n, **data} for n, data in g.nodes(data=True)]
        edges = [{"source": u, "target": v, **data} for u, v, data in g.edges(data=True)]
        self.docs.write_json(owner, self.filename, {"nodes": nodes, "edges": edges, "updated_at": time.time()})

    def link(self, owner: str, *, src_id: str, src_kind: str, src_label: str, relation: str, dst_id: str,
             dst_kind: str, dst_label: str, weight_delta: float = 1.0, evidence: str = "",
             index_vector: bool = True) -> None:
        """Add/strengthen ``src --relation--> dst`` (node and edge weights accumulate)."""
        now = time.time()
        with self._lock:
            g = self.load(owner)
            for nid, kind, label, delta in ((src_id, src_kind, src_label, weight_delta * 0.5),
                                            (dst_id, dst_kind, dst_label, weight_delta)):
                if nid not in g:
                    g.add_node(nid, kind=kind, label=label[:120], weight=0.0, updated_at=now)
                g.nodes[nid]["weight"] = round(float(g.nodes[nid].get("weight", 0.0)) + delta, 3)
                g.nodes[nid]["updated_at"] = now
            if g.has_edge(src_id, dst_id):
                e = g[src_id][dst_id]
                e["weight"] = round(float(e.get("weight", 0.0)) + weight_delta, 3)
                e["relation"] = relation
                e["updated_at"] = now
                if evidence:
                    e["evidence"] = evidence[:240]
            else:
                g.add_edge(src_id, dst_id, relation=relation, weight=round(weight_delta, 3), updated_at=now,
                           evidence=evidence[:240])
            self.save(owner, g)
        if index_vector and self.on_link is not None:
            self.on_link(owner, {"src_id": src_id, "src_label": src_label, "relation": relation, "dst_id": dst_id,
                                 "dst_label": dst_label, "weight_delta": weight_delta, "evidence": evidence, "t": now})

    def link_from_root(self, owner: str, *, relation: str, dst_id: str, dst_kind: str, dst_label: str,
                       weight_delta: float = 1.0, evidence: str = "", index_vector: bool = True) -> None:
        self.link(owner, src_id=ROOT_ID, src_kind="user", src_label=self.root_label, relation=relation,
                  dst_id=dst_id, dst_kind=dst_kind, dst_label=dst_label, weight_delta=weight_delta,
                  evidence=evidence, index_vector=index_vector)

    def snapshot(self, owner: str, *, max_nodes: int = 120, max_edges: int = 200) -> Dict[str, Any]:
        """UI/API view: nodes & edges sorted by weight, plus degree centrality and stats."""
        with self._lock:
            g = self.load(owner)
        deg = nx.degree_centrality(g) if g.number_of_nodes() > 1 else {}
        nodes = [{"id": n, "kind": str(d.get("kind") or "topic"), "label": str(d.get("label") or n),
                  "weight": float(d.get("weight") or 1.0), "centrality": round(float(deg.get(n, 0.0)), 3),
                  "updated_at": float(d.get("updated_at") or 0.0)} for n, d in g.nodes(data=True)]
        edges = [{"source": u, "target": v, "relation": str(d.get("relation") or "related_to"),
                  "weight": float(d.get("weight") or 1.0), "evidence": str(d.get("evidence") or ""),
                  "updated_at": float(d.get("updated_at") or 0.0)} for u, v, d in g.edges(data=True)]
        nodes.sort(key=lambda x: -x["weight"])
        edges.sort(key=lambda x: -x["weight"])
        return {"partner_id": owner, "nodes": nodes[:max_nodes], "edges": edges[:max_edges],
                "stats": {"node_count": len(nodes), "edge_count": len(edges),
                          "top_hubs": [n["label"] for n in nodes if n["id"] != ROOT_ID][:5]}}

    @staticmethod
    def empty(owner: str) -> Dict[str, Any]:
        return {"partner_id": owner, "nodes": [], "edges": [],
                "stats": {"node_count": 0, "edge_count": 0, "top_hubs": []}}
