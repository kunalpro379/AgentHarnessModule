from __future__ import annotations

import json
from typing import Any, Callable

from Agents.ContextMgmt.Budgeter import (Block, BudgetError, ContextBudgeter,
                                              Section)
from Agents.ContextMgmt.Builder import Context, ContextBuilder, task_section
from Agents.ContextMgmt.Tokens import (count_message_tokens, count_tokens,
                                             truncate_to_tokens)
from Agents.Memory.AgentMemory import AgentMemory
from Agents.Types.Messages import Message

SECTIONS = [
    Section("instructions", "instructions"),
    Section("extras", "extras"),
    Section("memory", "memory", max_tokens=400),
    Section("task", "task"),
    Section("events", "events", min_tokens=60),
]
_FRAME = 4


def _dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def count_chat_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        total += _FRAME + count_tokens(m.get("content") or "")
        for c in m.get("tool_calls", []):
            total += count_tokens(c["function"]["name"]) + count_tokens(
                str(c["function"]["arguments"]))
    return total


def group_turns(history: list[Message]) -> list[list[Message]]:
    turns: list[list[Message]] = []
    for m in history:
        if m.role == "tool" and turns:
            turns[-1].append(m)
        else:
            turns.append([m])
    return turns


def _render_turn(turn: list[Message]) -> str:
    parts = []
    for m in turn:
        parts.append(m.content or "")
        parts += [f"{c.name} {_dumps(c.arguments)}" for c in m.tool_calls]
    return "\n".join(p for p in parts if p)


class MemoryContextBuilder(ContextBuilder):
    def __init__(self, budget: int, memory: AgentMemory | None = None,
                 instructions: str | None = None,
                 clock: Callable[[], float] = lambda: 0.0, k: int = 6,
                 query_fn: Callable[[Any], str] | None = None,
                 sections: dict | None = None) -> None:
        super().__init__(instructions=instructions) if instructions else super().__init__()
        self.sections = dict(sections or {})
        self.budget = budget
        self.memory = memory
        self.clock = clock
        self.k = k
        self.query_fn = query_fn or (
            lambda s: f"{s.task} {s.extra.get('last_error', '')}")
        self.budgeter = ContextBudgeter(SECTIONS)

    def build(self, state: Any, history: list[Message], tools: list[dict]) -> Context:
        tools_cost = check_tools_fit(tools, self.budget)
        room = self.budget - tools_cost
        blocks = [Block("instructions", self.instructions, required=True,
                        compressible=False, id="instructions"),
                  Block("task", task_section(state), required=True, id="task")]
        names = []
        for name, fn in self.sections.items():
            if text := fn(state):
                names.append(name)
                blocks.append(Block("extras", text, value=0.6, order=len(names),
                                    id=f"extra:{name}"))
        if self.memory is not None:
            if self.memory.working is not None:
                blocks.append(Block("task", self.memory.working.render(), required=True,
                                    order=1, id="working"))
            for i, note in enumerate(self.memory.session_notes):
                blocks.append(Block("task", f"today only: {note}", value=1.0,
                                    order=2 + i, id=f"note{i}"))
            blocks += self.memory.memory_blocks(self.query_fn(state), self.clock(), self.k)
        turns = group_turns(history)
        share = (room - sum(self.budgeter.cost(b) for b in blocks if b.required)) // 2
        for i, turn in enumerate(turns):
            newest, first = i == len(turns) - 1, i == 0
            text = _render_turn(turn)
            if first and not newest:
                text = truncate_to_tokens(text, max(self.budgeter.min_compressed, share))
            blocks.append(Block("events", text, value=0.3 + 0.7 * (i + 1) / len(turns),
                                order=i, required=newest or first, id=f"turn{i}",
                                overhead=_FRAME * len(turn) + 4))
        packed = self.budgeter.pack(blocks, room)
        by_id = {b.id: b for b in packed.blocks}

        def section_text(section: str) -> str:
            return "\n".join(b.text for b in sorted(
                (b for b in packed.blocks if b.section == section), key=lambda b: b.order))

        parts = {"instructions": self.instructions}
        parts |= {name: by_id[f"extra:{name}"].text for name in names
                  if f"extra:{name}" in by_id}
        if memory_text := section_text("memory"):
            parts["memory"] = f"## Relevant memory\n{memory_text}"
        parts["task"] = section_text("task")
        system = "\n\n".join(parts.values())
        kept: list[dict] = []
        for i, turn in enumerate(turns):
            b = by_id.get(f"turn{i}")
            if b is not None:
                kept += _turn_messages(turn, b, self.budgeter)
        breakdown = {name: count_tokens(text) for name, text in parts.items()}
        breakdown["tools"] = tools_cost
        breakdown["history"] = count_chat_tokens(kept)
        return Context([{"role": "system", "content": system}] + kept, tools, breakdown)


def check_tools_fit(tools: list[dict], budget: int) -> int:
    cost = count_tokens(_dumps(tools))
    if cost >= budget:
        raise BudgetError(
            f"the tool schemas alone cost ~{cost} tokens, budget is {budget}: "
            "raise the budget or register fewer tools")
    return cost


def _turn_messages(turn: list[Message], block: Block, budgeter: ContextBudgeter) -> list[dict]:
    dicts = [m.to_dict() for m in turn]
    room = budgeter.counter(block.text)
    total = count_tokens(_render_turn(turn))
    if room >= total:
        return dicts

    def shrink(text: str, keep: str = "head") -> str:
        return truncate_to_tokens(text, max(8, room * count_tokens(text) // total),
                                  keep=keep)

    for d in dicts:
        if d.get("content"):
            d["content"] = shrink(d["content"],
                                  "both" if d["role"] == "tool" else "head")
        for c in d.get("tool_calls", []):
            fn = c["function"]
            raw = fn.get("arguments", "{}")
            try:
                args = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except (json.JSONDecodeError, TypeError):
                args = None
            if isinstance(args, dict):
                fn["arguments"] = json.dumps(
                    {k: shrink(v) if isinstance(v, str) else v for k, v in args.items()},
                    ensure_ascii=False)
            elif isinstance(raw, str):
                fn["arguments"] = shrink(raw)
    return dicts
