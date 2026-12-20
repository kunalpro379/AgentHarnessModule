from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.ContextMgmt.Stash import Stash
from Agents.ContextMgmt.Tokens import count_tokens

_PERCENT_RE = re.compile(r"^(\d+(?:\.\d+)?)%$")


def parse_quantity(value: int | str | float | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        m = _PERCENT_RE.match(value.strip())
        if m:
            return float(m.group(1)) / 100.0
        try:
            return float(value)
        except ValueError:
            return None
    return float(value)


@dataclass
class OffloadConditions:
    context_utilization: int | str | None = None
    block_threshold: int | str | None = None
    preserve_recent: int | str | None = None


@dataclass
class ResolvedConditions:
    utilization: float | None = None
    block_threshold_tokens: int | None = None
    preserve_recent: int = 0
    has_any: bool = False

    @classmethod
    def build(cls, c: OffloadConditions | None) -> "ResolvedConditions":
        if c is None:
            return cls()
        util = parse_quantity(c.context_utilization)
        if isinstance(c.context_utilization, str) and c.context_utilization.strip().endswith("%"):
            util = util  # already fraction
        elif isinstance(c.context_utilization, (int, float)) and c.context_utilization > 1:
            util = c.context_utilization / 100.0
        threshold = parse_quantity(c.block_threshold)
        if isinstance(c.block_threshold, (int, float)) and c.block_threshold > 10000:
            threshold = threshold  # assume tokens when huge
        preserve = parse_quantity(c.preserve_recent)
        preserve_n = int(preserve) if preserve is not None and preserve <= 1000 else 0
        if isinstance(c.preserve_recent, str) and c.preserve_recent.strip().endswith("%") and preserve is not None:
            preserve_n = -1  # fraction marker handled at apply time
        return cls(utilization=util, block_threshold_tokens=int(threshold) if threshold else None,
                   preserve_recent=preserve_n,
                   has_any=any(v is not None for v in
                               (c.context_utilization, c.block_threshold, c.preserve_recent)))


@dataclass
class ContextState:
    messages: list[dict[str, Any]]
    utilization: float = 0.0
    overflow: bool = False
    stash: Stash | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def message_tokens(msg: dict[str, Any]) -> int:
    content = msg.get("content")
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
    return count_tokens(text or "")


def total_tokens(messages: list[dict[str, Any]]) -> int:
    return sum(message_tokens(m) for m in messages)


def is_tool_result(msg: dict[str, Any]) -> bool:
    return msg.get("role") == "tool" or msg.get("name") == "tool_result"


def placeholder(ref: str | None, preview: str, tokens: int) -> str:
    body = preview or "[content offloaded]"
    if ref:
        body += f" [ref: {ref}]"
    body += f" [~{tokens} tokens]"
    return body


class BaseOffloadStrategy:
    name = "offload:base"

    def __init__(self, method: str, target: str,
                 conditions: OffloadConditions | None = None):
        self.method = method
        self.target = target
        self.name = f"offload:{method}:{target}"
        self._preview_tokens = 750
        self._conditions = ResolvedConditions.build(conditions)

    def when(self, *, context_utilization=None, block_threshold=None,
             preserve_recent=None) -> "BaseOffloadStrategy":
        import copy
        new = copy.copy(self)
        new._conditions = ResolvedConditions.build(OffloadConditions(
            context_utilization=context_utilization,
            block_threshold=block_threshold,
            preserve_recent=preserve_recent))
        return new

    def _matches(self, msg: dict[str, Any]) -> bool:
        if msg.get("role") == "system":
            return False
        if self.target == "*":
            return True
        if self.target == "tool_results":
            return is_tool_result(msg)
        if self.target == "text":
            return msg.get("role") in ("user", "assistant")
        return False

    def _should_fire(self, state: ContextState) -> bool:
        c = self._conditions
        if state.overflow:
            return True
        if not c.has_any:
            return True
        if c.utilization is not None and state.utilization < c.utilization:
            return False
        return True

    def _preserve_count(self, matched: list[dict[str, Any]]) -> int:
        c = self._conditions
        if c.preserve_recent <= 0:
            return 0
        if c.preserve_recent == -1:
            return max(1, int(len(matched) * 0.3))
        return min(c.preserve_recent, len(matched))

    def apply(self, state: ContextState) -> bool:
        if not self._should_fire(state):
            return False
        msgs = state.messages
        matched_idx = [i for i, m in enumerate(msgs) if self._matches(m)]
        if not matched_idx:
            return False
        matched_msgs = [msgs[i] for i in matched_idx]
        keep_n = self._preserve_count(matched_msgs)
        victims = matched_idx[:-keep_n] if keep_n else matched_idx

        threshold = self._conditions.block_threshold_tokens or 0
        changed = False
        for i in victims:
            msg = msgs[i]
            toks = message_tokens(msg)
            if self.method == "drop":
                if toks <= 0:
                    continue
                ref = None
                if state.stash is not None:
                    ref = state.stash.store(f"drop_{i}_{toks}", msg)
                msg["content"] = placeholder(ref, "", toks)
                msg["offloaded"] = {"method": "drop", "ref": ref, "tokens": toks}
                changed = True
            elif self.method == "truncate":
                content = msg.get("content") or ""
                if not isinstance(content, str):
                    content = json.dumps(content, ensure_ascii=False, default=str)
                if count_tokens(content) <= threshold and threshold:
                    continue
                preview_tokens = getattr(self, "_preview_tokens", 750)
                from Agents.ContextMgmt.Tokens import truncate_to_tokens
                preview = truncate_to_tokens(content, preview_tokens)
                ref = None
                if state.stash is not None:
                    ref = state.stash.store(f"trunc_{i}_{toks}", content)
                msg["content"] = placeholder(ref, preview, toks)
                msg["offloaded"] = {"method": "truncate", "ref": ref, "tokens": toks}
                changed = True
            elif self.method == "summarize":
                summarizer = state.metadata.get("summarizer")
                content = msg.get("content") or ""
                if not isinstance(content, str):
                    content = json.dumps(content, ensure_ascii=False, default=str)
                if count_tokens(content) < 200 and not state.overflow:
                    continue
                if summarizer:
                    try:
                        summary = summarizer(content)
                    except Exception:
                        summary = content[:500]
                else:
                    summary = content[:500]
                ref = None
                if state.stash is not None:
                    ref = state.stash.store(f"sum_{i}_{toks}", content)
                msg["content"] = placeholder(ref, str(summary)[:1500], toks)
                msg["offloaded"] = {"method": "summarize", "ref": ref, "tokens": toks}
                changed = True
        return changed


class EmergencyTruncateStrategy(BaseOffloadStrategy):
    name = "offload:emergency_truncate"

    def __init__(self):
        super().__init__("truncate", "*")
        self.name = "offload:emergency_truncate"

    def apply(self, state: ContextState) -> bool:
        msgs = state.messages
        system = [m for m in msgs if m.get("role") == "system"]
        rest = [m for m in msgs if m.get("role") != "system"]
        if len(rest) <= 4:
            largest = max(rest, key=message_tokens, default=None)
            if largest is None:
                return False
            content = largest.get("content") or ""
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, default=str)
            if count_tokens(content) < 500:
                return False
            from Agents.ContextMgmt.Tokens import truncate_to_tokens
            largest["content"] = truncate_to_tokens(content, 400)
            largest["offloaded"] = {"method": "emergency_truncate"}
            return True
        keep = rest[-4:]
        dropped = rest[:-4]
        if state.stash is not None:
            ref = state.stash.store(f"elided_{len(dropped)}", dropped)
        else:
            ref = None
        marker = {"role": "user",
                  "content": f"[... {len(dropped)} earlier messages elided"
                             + (f", ref: {ref}" if ref else "") + " ...]"}
        state.messages = system + [marker] + keep
        return True


class Offload:
    """Factory for offload strategies (strands parity)."""

    @staticmethod
    def truncate(target: str = "tool_results",
                 config: dict[str, Any] | None = None) -> BaseOffloadStrategy:
        cfg = config or {}
        preview = cfg.get("preview_tokens", 750)
        strat = BaseOffloadStrategy("truncate", target,
                                    OffloadConditions(
                                        block_threshold=cfg.get("block_threshold")))
        strat._preview_tokens = preview
        return strat

    @staticmethod
    def summarize(target: str = "*",
                  config: dict[str, Any] | None = None) -> BaseOffloadStrategy:
        cfg = config or {}
        return BaseOffloadStrategy("summarize", target,
                                   OffloadConditions(
                                       context_utilization=cfg.get("context_utilization"),
                                       preserve_recent=cfg.get("preserve_recent")))

    @staticmethod
    def drop(target: str = "*",
             config: dict[str, Any] | None = None) -> BaseOffloadStrategy:
        cfg = config or {}
        return BaseOffloadStrategy("drop", target,
                                   OffloadConditions(
                                       context_utilization=cfg.get("context_utilization"),
                                       preserve_recent=cfg.get("preserve_recent")))
