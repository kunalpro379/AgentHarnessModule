"""Memory quality numbers: fact-extraction recall and retrieval Recall@k / MRR, plus write/read latency.

Offline and deterministic by default (rule extractor + the engine's own embedder). Pass ``complete`` to also
measure the LLM second pass on the same labelled messages.

    from Agents.Memory.Evaluation import run_eval
    print(run_eval())
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

# message -> (attribute substring, value substring) that a good extractor must capture
FACT_CASES: List[Tuple[str, Tuple[str, str]]] = [
    ("My name is Kunal Shah.", ("name", "kunal")),
    ("I live in Pune.", ("location", "pune")),
    ("I work at HDFC Bank.", ("work", "hdfc")),
    ("I prefer Excel reports.", ("preference", "excel")),
    ("My preferred language is Hindi.", ("language", "hindi")),
    ("My risk appetite is moderate.", ("risk", "moderate")),
    ("My monthly SIP budget is 25000.", ("budget", "25000")),
    ("The risk profile for Asha is aggressive.", ("risk profile", "aggressive")),
    ("Asha's goal is retirement at 55.", ("goal", "retirement")),
    ("I'm based out of Mumbai these days, moved last year.", ("location", "mumbai")),
    ("Please always send me the summary before the call.", ("summary", "before")),
    ("Our client Rohan wants low volatility funds.", ("rohan", "volatility")),
    ("I usually review portfolios on Mondays.", ("review", "monday")),
    ("My daughter was born in 2019 and I am saving for her education.", ("education", "daughter")),
    ("I never invest in crypto.", ("crypto", "never")),
    ("Remember that Meera retires in 2031.", ("meera", "2031")),
]

NOTES = [
    "Kunal prefers monthly Excel reports for all SIP clients",
    "Asha holds HDFC Flexi Cap and wants to add an ELSS fund",
    "Rohan has low risk tolerance and avoids small cap funds",
    "Meera plans to retire in 2031 and needs a debt-heavy allocation",
    "The compliance team requires KYC refresh every two years",
    "Quarterly review meeting with the Pune branch is on the first Monday",
    "Client Dev asked about tax saving options under section 80C",
    "Preferred reporting language for the Mumbai office is Hindi",
    "Nifty 50 index funds were recommended for the long term goals",
    "Sanjay complained about delayed redemption of his liquid fund",
]
# (query, index into NOTES that should be found)
QUERIES: List[Tuple[str, int]] = [
    ("what report format does Kunal like", 0),
    ("which fund does Asha already own", 1),
    ("who is afraid of risk and avoids small caps", 2),
    ("when is Meera going to retire", 3),
    ("how often must KYC be refreshed", 4),
    ("when do we meet the Pune branch", 5),
    ("who asked about 80C tax saving", 6),
    ("which language does the Mumbai office want reports in", 7),
    ("what was suggested for long term goals", 8),
    ("who had a problem with redemption", 9),
]


def _fact_hit(engine: Any, user: str, attr: str, val: str) -> bool:
    for f in engine.repo.load_facts(user) or []:
        f = f if isinstance(f, dict) else dict(f)
        a, v = str(f.get("attribute", "")).lower(), str(f.get("value", "")).lower()
        if (attr in a or attr in v) and val in v:
            return True
    return False


def eval_facts(complete: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    """Share of labelled messages from which the right fact is stored."""
    from Agents.Memory.Engine import MemoryEngine

    rule_hits = llm_hits = 0
    for i, (text, (attr, val)) in enumerate(FACT_CASES):
        user = f"eval_fact_{i}"
        e = MemoryEngine()
        e.llm_facts = False
        e.observe(user, text, reject_pii=False)
        rule = _fact_hit(e, user, attr, val)
        rule_hits += rule
        if complete is not None:
            e2 = MemoryEngine(complete=complete)
            e2.observe(user, text, reject_pii=False)
            e2.extract_facts_llm(user, text)
            llm_hits += rule or _fact_hit(e2, user, attr, val)
    n = len(FACT_CASES)
    out = {"cases": n, "rule_recall": round(rule_hits / n, 3)}
    if complete is not None:
        out["rule_plus_llm_recall"] = round(llm_hits / n, 3)
    return out


def eval_retrieval(k: int = 5) -> Dict[str, Any]:
    from Agents.Memory.Engine import MemoryEngine

    e = MemoryEngine()
    e.llm_facts = False
    user = "eval_retrieval"
    t0 = time.perf_counter()
    for n in NOTES:
        e.remember(user, n, memory_type="semantic")
    write_ms = (time.perf_counter() - t0) * 1000 / len(NOTES)
    hit1 = hitk = 0
    rr = 0.0
    t0 = time.perf_counter()
    for q, want in QUERIES:
        hits = e.retrieve_all_tiers(user, q, k=k)
        texts = [str(h.get("text", "")) for h in hits if h.get("source") != "cognee"]
        rank = next((i for i, t in enumerate(texts) if NOTES[want][:40] in t), None)
        if rank is not None:
            hitk += 1
            hit1 += rank == 0
            rr += 1.0 / (rank + 1)
    read_ms = (time.perf_counter() - t0) * 1000 / len(QUERIES)
    n = len(QUERIES)
    return {"queries": n, "recall@1": round(hit1 / n, 3), f"recall@{k}": round(hitk / n, 3), "mrr": round(rr / n, 3),
            "write_ms": round(write_ms, 1), "read_ms": round(read_ms, 1)}


def run_eval(complete: Optional[Callable[..., Any]] = None) -> Dict[str, Any]:
    return {"facts": eval_facts(complete), "retrieval": eval_retrieval()}


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    sys.path[:0] = [str(root), str(root / "Application")]
    print(json.dumps(run_eval(), indent=2))
