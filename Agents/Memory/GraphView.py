"""The memory graph shown in the UI: key entities and how they relate. Nothing else.

Sources, merged by entity name so the same person/fund is one node:
* Cognee's LLM-extracted ``Entity`` nodes and the relations between them.
* Structured facts (subject --[attribute]--> value), read live from the fact store, so a superseded or
  forgotten fact disappears on the next read.

Memory-tier bookkeeping (topics, dreams, preferences, HITL, chunks, entity types, the user hub) is not part of
this picture. Entities without any relation are left out; the rest are ranked by how connected they are.
"""
from __future__ import annotations

from typing import Any, Dict, List

MAX_NODES = 150
_STRUCTURAL = {"is_a", "contains", "made_from", "belongs_to_set", "instance_of"}


def _key(label: str) -> str:
    return " ".join(str(label).lower().split())


def merged_memory_graph(engine: Any, user_id: str) -> Dict[str, Any]:
    nodes: Dict[str, Dict[str, Any]] = {}            # id -> node
    by_label: Dict[str, str] = {}                    # normalized label -> id
    edges: Dict[tuple, Dict[str, Any]] = {}

    def entity(label: str, source: str, nid: str, props: Dict[str, Any] | None = None, kind: str = "entity") -> str:
        k = _key(label)
        if k in by_label:
            n = nodes[by_label[k]]
            n["weight"] += 1.0
            if n["kind"] == "entity" and kind != "entity":
                n["kind"] = kind
            if source not in n["sources"]:
                n["sources"].append(source)
            return n["id"]
        by_label[k] = nid
        nodes[nid] = {"id": nid, "label": str(label)[:80], "kind": kind, "weight": 1.0, "source": source,
                      "sources": [source], "properties": props or {}}
        return nid

    def link(a: str, b: str, relation: str, weight: float, evidence: str) -> None:
        if a == b:
            return
        key = (a, b, relation)
        if key in edges:
            edges[key]["weight"] += weight
        else:
            edges[key] = {"source": a, "target": b, "relation": relation, "weight": weight, "evidence": evidence}

    # --- facts as triples (read live)
    fact_count = 0
    try:
        facts = engine.repo.load_facts(user_id) or []
    except Exception:
        facts = []
    for f in facts:
        f = f if isinstance(f, dict) else dict(f)
        if str(f.get("status") or "active") != "active" or f.get("valid_to"):
            continue
        subj, attr, val = (str(f.get(k) or "").strip() for k in ("subject", "attribute", "value"))
        if not (subj and attr and val):
            continue
        me = _key(subj) in ("user", "me", "self", "i")
        s = entity("You" if me else subj, "memory", f"fact_s:{_key(subj)}"[:160], kind="you" if me else "entity")
        v = entity(val, "memory", f"fact_v:{_key(val)}"[:160])
        link(s, v, attr, float(f.get("confidence") or 1),
             f"fact · {round(float(f.get('confidence') or 0) * 100)}% sure · seen {f.get('support') or 1}x")
        fact_count += 1

    # --- Cognee entities and the relations between them
    rt = getattr(engine, "cognee_runtime", None)
    cg = rt.graph(user_id) if rt is not None else None
    cg_ids: Dict[str, str] = {}
    cg_edges = 0
    if cg:
        type_label = {str(n["id"]): str(n.get("label") or "").strip().lower()
                      for n in cg.get("nodes", []) if n.get("type") == "EntityType"}
        etype: Dict[str, str] = {}
        for e in cg.get("edges", []):
            t = type_label.get(str(e["target"]))
            if t and str(e.get("label") or "") == "is_a":
                etype[str(e["source"])] = t
        for n in cg.get("nodes", []):
            if n.get("type") != "Entity":
                continue
            label = str(n.get("label") or n["id"]).strip()
            if not label:
                continue
            props = {k: v for k, v in (n.get("properties") or {}).items()
                     if isinstance(v, (str, int, float, bool)) and k in ("description", "name", "type")}
            cg_ids[str(n["id"])] = entity(label, "cognee", f"cg:{n['id']}", props,
                                          kind=etype.get(str(n["id"])) or "entity")
        for e in cg.get("edges", []):
            s, t = cg_ids.get(str(e["source"])), cg_ids.get(str(e["target"]))
            rel = str(e.get("label") or "related")
            if s and t and rel not in _STRUCTURAL:
                link(s, t, rel, 1.0, "")
                cg_edges += 1

    # --- keep related entities only, strongest first
    degree: Dict[str, int] = {}
    for (a, b, _), _e in edges.items():
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    keep = sorted((i for i in nodes if degree.get(i)), key=lambda i: -degree[i])[:MAX_NODES]
    keep_set = set(keep)
    out_nodes: List[Dict[str, Any]] = []
    for i in keep:
        n = dict(nodes[i])
        n["weight"] = float(degree[i])
        n["source"] = "cognee" if "cognee" in n.pop("sources") else "memory"
        out_nodes.append(n)
    out_edges = [e for e in edges.values() if e["source"] in keep_set and e["target"] in keep_set]
    return {"nodes": out_nodes, "edges": out_edges,
            "stats": {"nodes": len(out_nodes), "edges": len(out_edges),
                      "types": {k: sum(1 for n in out_nodes if n["kind"] == k) for k in {n["kind"] for n in out_nodes}},
                      "cognee_nodes": sum(1 for n in out_nodes if n["source"] == "cognee"),
                      "cognee_edges": cg_edges, "facts": fact_count},
            "cognee": rt.status() if rt is not None else {"runtime": "off"}}
