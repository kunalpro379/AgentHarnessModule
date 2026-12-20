"""Preset tables behind the chat run-controls (Thinking, Accuracy, Knowledge relevance).

These are defaults, not constants of the product: set RUN_CONTROLS_PRESETS to a JSON file with the same shape
(any subset of keys) to change a budget, a label or add a level without touching code.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any, Dict

DEFAULT_PRESETS: Dict[str, Any] = {
    # How much the agent may work before it must answer. `max_steps` is the model-call budget of the agent loop;
    # `max_tool_calls` is the budget of real (non-bookkeeping) tool calls and is always kept below max_steps so the
    # agent gets a chance to write its answer. `max_identical_calls`: how often the same tool+arguments may run
    # (further repeats get the earlier result back instead of running again).
    "thinking": {
        "low": {
            "label": "Low", "description": "Fast. Answers directly with the fewest tool calls.",
            "max_steps": 6, "max_tool_calls": 3, "max_identical_calls": 1, "max_loop_recoveries": 1,
            "reasoning_effort": "low", "plan_first": False, "verify": False, "allow_delegation": False,
        },
        "medium": {
            "label": "Medium", "description": "Balanced. A short investigation, then the answer.",
            "max_steps": 18, "max_tool_calls": 14, "max_identical_calls": 1, "max_loop_recoveries": 3,
            "reasoning_effort": "medium", "plan_first": False, "verify": False, "allow_delegation": False,
        },
        "high": {
            "label": "High", "description": "Plans first, uses more tools, double-checks key numbers.",
            "max_steps": 28, "max_tool_calls": 22, "max_identical_calls": 2, "max_loop_recoveries": 3,
            "reasoning_effort": "high", "plan_first": True, "verify": True, "allow_delegation": True,
        },
        "ultra": {
            "label": "Ultra", "description": "Deepest. Plans, researches widely, verifies every figure before answering.",
            "max_steps": 60, "max_tool_calls": 48, "max_identical_calls": 2, "max_loop_recoveries": 4,
            "reasoning_effort": "high", "plan_first": True, "verify": True, "allow_delegation": True,
        },
    },
    # What counts as a good answer. `top_k_delta` adjusts how many knowledge passages are retrieved.
    "accuracy": {
        "standard": {
            "label": "Standard", "description": "Helpful and concise. Cites sources when it has them.",
            "top_k_delta": 0, "evidence_required": False, "refuse_without_evidence": False,
            "rules": ["Cite the source (document and page, or tool result) for facts you take from it."],
        },
        "high": {
            "label": "High", "description": "Every number and fact must come from a source or a tool result.",
            "top_k_delta": 2, "evidence_required": True, "refuse_without_evidence": False,
            "rules": ["Every figure and factual claim must come from a tool result or a knowledge-base citation.",
                      "If evidence for part of the question is missing, say exactly what is missing."],
        },
        "strict": {
            "label": "Strict", "description": "Answers only from retrieved evidence. Says 'not found' instead of guessing.",
            "top_k_delta": 3, "evidence_required": True, "refuse_without_evidence": True,
            "rules": ["Answer ONLY from tool results and knowledge-base passages. Do not use general knowledge for facts.",
                      "If the evidence does not contain the answer, reply that it was not found. Never infer or estimate.",
                      "Quote the supporting source for every figure."],
        },
    },
    # How closely retrieved knowledge must match. The cut is relative to the best passage's score, so it works for any scorer.
    "kb_relevance": {
        "broad": {"label": "Broad", "description": "More passages, looser match. Good for exploring.",
                  "top_k_delta": 3, "min_relative_score": 0.0},
        "balanced": {"label": "Balanced", "description": "Default mix of coverage and precision.",
                     "top_k_delta": 0, "min_relative_score": 0.35},
        "strict": {"label": "Strict", "description": "Only passages that closely match the question.",
                   "top_k_delta": -1, "min_relative_score": 0.6},
    },
    "defaults": {"flow": "general", "thinking": "medium", "accuracy": "standard", "kb_relevance": "balanced",
                 "web": False, "browser": False, "strict_flow": True},
    # Tools that never count against a flow or the tool budget (bookkeeping the agent needs to work).
    "infra_tools": ["update_plan", "load_skill", "ask_human", "__ask_human__", "retrieve_offloaded_context",
                    "log_capability_gap", "recall", "search_memory", "past_runs"],
    # Sub-agent tools: only available when the thinking level allows delegation (or the flow names them explicitly).
    "delegation_tools": ["delegate_*", "call_agent*", "message_agent", "agent_directory", "background_agent*",
                         "manage_background*", "spawn_*"],
    # Tools that reach the internet. Removed when the user turns the matching switch off.
    "web_tools": ["web_search", "fetch_url"],
    "browser_tools": ["browse_web", "mcp_agent_browser_*", "mcp_agent-browser_*"],
    # Model providers known to accept a `reasoning_effort` request field.
    "effort_providers": ["nvidia"],
}

_lock = threading.Lock()
_cache: Dict[str, Any] | None = None


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_presets(refresh: bool = False) -> Dict[str, Any]:
    global _cache
    with _lock:
        if _cache is not None and not refresh:
            return _cache
        merged = copy.deepcopy(DEFAULT_PRESETS)
        path = os.environ.get("RUN_CONTROLS_PRESETS", "").strip()
        if path and Path(path).is_file():
            try:
                merged = _merge(merged, json.loads(Path(path).read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass                                       # a bad override file must never break chat
        _cache = merged
        return merged
