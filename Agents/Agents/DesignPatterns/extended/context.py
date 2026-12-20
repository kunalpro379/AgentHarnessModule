from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, call_json, call_text, now_ms,
)
from Agents.ContextMgmt.Tokens import count_tokens, truncate_to_tokens
from Agents.LLM.Model import ModelProvider


class AnchoredCompaction:
    """P2-17 Anchored Structured Context Compaction — keep anchors verbatim."""

    name = "anchored_compaction"

    def __init__(self, anchor_roles: tuple[str, ...] = ("system", "user"),
                 keep_tail: int = 6):
        self.anchor_roles = anchor_roles
        self.keep_tail = keep_tail

    def compact(self, messages: list[dict]) -> list[dict]:
        if len(messages) <= self.keep_tail + 2:
            return messages
        anchors = [m for m in messages if m.get("role") in self.anchor_roles][:2]
        tail = messages[-self.keep_tail:]
        middle = messages[len(anchors):len(messages) - self.keep_tail]
        if not middle:
            return messages
        summary = "[compacted: " + str(len(middle)) + " messages elided]"
        return anchors + [{"role": "user", "content": summary}] + tail

    def run(self, messages: list[dict], **kw: Any) -> PatternResult:
        out = self.compact(messages)
        return PatternResult(success=True, output=out,
                             metadata={"before": len(messages), "after": len(out)})


class ContextBudgetGovernor:
    """P2-39 Context Budget as Governed Resource — allocate & enforce caps."""

    name = "context_budget_governor"

    def __init__(self, budget_tokens: int):
        self.budget_tokens = budget_tokens
        self.allocations: dict[str, int] = {}

    def allocate(self, name: str, tokens: int) -> bool:
        used = sum(self.allocations.values())
        if used + tokens > self.budget_tokens:
            return False
        self.allocations[name] = tokens
        return True

    def utilization(self) -> float:
        return sum(self.allocations.values()) / max(1, self.budget_tokens)

    def run(self, allocations: dict[str, int] | None = None, **kw: Any) -> PatternResult:
        if allocations:
            ok = all(self.allocate(k, int(v)) for k, v in allocations.items())
            return PatternResult(success=ok, output=dict(self.allocations))
        return PatternResult(success=True,
                             output={"allocations": self.allocations,
                                     "utilization": round(self.utilization(), 3)})


class ContextAnxietyManager:
    """P2-40 Context Window Anxiety — proactively trim when nearing limit."""

    name = "context_anxiety_manager"

    def __init__(self, budget_tokens: int, warn_at: float = 0.75,
                 trim_to: float = 0.6):
        self.budget_tokens = budget_tokens
        self.warn_at = warn_at
        self.trim_to = trim_to

    def check(self, messages: list[dict]) -> dict[str, Any]:
        total = sum(count_tokens(str(m.get("content", ""))) for m in messages)
        util = total / max(1, self.budget_tokens)
        if util >= self.warn_at:
            return {"action": "trim", "utilization": round(util, 3),
                    "target_tokens": int(self.budget_tokens * self.trim_to)}
        if util >= 0.9:
            return {"action": "emergency", "utilization": round(util, 3)}
        return {"action": "ok", "utilization": round(util, 3)}

    def run(self, messages: list[dict], **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.check(messages))


class AutoCompactor:
    """P2-41 Context Window Auto-Compaction — summarize oldest when over limit."""

    name = "auto_compaction"

    def __init__(self, model: ModelProvider, budget_tokens: int,
                 keep_recent: int = 8):
        self.model = model
        self.budget_tokens = budget_tokens
        self.keep_recent = keep_recent

    def compact(self, messages: list[dict]) -> tuple[list[dict], bool]:
        total = sum(count_tokens(str(m.get("content", ""))) for m in messages)
        if total <= self.budget_tokens or len(messages) <= self.keep_recent + 1:
            return messages, False
        head = messages[1:-self.keep_recent]
        tail = messages[-self.keep_recent:]
        try:
            summary = call_text(
                self.model,
                "Summarize these conversation messages preserving facts, decisions, file paths and state. Be terse.",
                json.dumps(head, ensure_ascii=False, default=str)[:14000])
        except Exception:
            summary = f"[{len(head)} messages elided]"
        out = [messages[0],
               {"role": "user", "content": f"[context summary]\n{summary}"}] + tail
        return out, True

    def run(self, messages: list[dict], **kw: Any) -> PatternResult:
        out, changed = self.compact(messages)
        return PatternResult(success=True, output=out,
                             metadata={"changed": changed})


class ContextMinimizer:
    """P2-42 Context-Minimization — strip noise fields before sending to model."""

    name = "context_minimization"

    NOISE_KEYS = {"id", "timestamp", "ts", "created_at", "updated_at", "trace", "debug"}

    def minimize(self, messages: list[dict]) -> list[dict]:
        def clean(v: Any) -> Any:
            if isinstance(v, dict):
                return {k: clean(x) for k, x in v.items() if k not in self.NOISE_KEYS}
            if isinstance(v, list):
                return [clean(x) for x in v]
            if isinstance(v, str) and len(v) > 4000:
                return v[:4000] + "…[truncated]"
            return v
        return [{**m, "content": clean(m.get("content", m))} for m in messages]

    def run(self, messages: list[dict], **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.minimize(messages))


class CuratedContextWindow:
    """P2-50 Curated Code Context — rank & select relevant files/snippets."""

    name = "curated_code_context"

    def __init__(self, workspace: Path | str, max_tokens: int = 4000):
        self.root = Path(workspace)
        self.max_tokens = max_tokens

    def select(self, task: str, files: dict[str, str] | None = None) -> str:
        if files is None:
            files = self._scan()
        q = set(task.lower().split())
        scored = []
        for path, text in files.items():
            score = len(q & set(path.lower().replace("_", " ").replace("/", " ").split()))
            score += sum(1 for w in q if w in text[:2000].lower()) * 0.1
            scored.append((score, path, text))
        scored.sort(key=lambda x: -x[0])
        out, used = [], 0
        for _, path, text in scored:
            t = count_tokens(text)
            if used + t > self.max_tokens or not path:
                continue
            out.append(f"### {path}\n{text[:6000]}")
            used += t
        return "\n\n".join(out)

    def _scan(self, exts: tuple[str, ...] = (".py", ".ts", ".tsx", ".js", ".jsx")) -> dict[str, str]:
        files = {}
        if not self.root.exists():
            return files
        for p in self.root.rglob("*"):
            if p.suffix in exts and "node_modules" not in str(p) and ".git" not in str(p):
                try:
                    if p.stat().st_size < 200_000:
                        files[str(p.relative_to(self.root))] = p.read_text(
                            encoding="utf-8", errors="replace")[:8000]
                except OSError:
                    continue
        return files

    def run(self, task: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.select(task))


class ProgressiveDisclosure:
    """P2-140 Progressive Disclosure — outlines first, expand on demand."""

    name = "progressive_disclosure"

    def __init__(self, model: ModelProvider):
        self.model = model

    def outline(self, document: str) -> str:
        return call_text(self.model,
                         "Produce a structured outline (headings + 1-line summaries) of this document.",
                         document[:20000])

    def expand(self, document: str, section: str) -> str:
        return call_text(self.model,
                         f"Expand only the section about '{section}' from the document.",
                         document[:20000])

    def run(self, document: str = "", section: str = "", **kw: Any) -> PatternResult:
        try:
            out = self.expand(document, section) if section else self.outline(document)
            return PatternResult(success=True, output=out)
        except Exception as exc:
            return PatternResult(success=False, error=str(exc))


class SemanticContextFilter:
    """P2-158 Semantic Context Filtering — keep only relevant context items."""

    name = "semantic_context_filter"

    def __init__(self, model: ModelProvider | None = None):
        self.model = model

    def filter(self, task: str, items: list[str], keep_ratio: float = 0.4) -> list[str]:
        if not items:
            return []
        if self.model is None:
            q = set(task.lower().split())
            scored = sorted(items, key=lambda s: -len(q & set(s.lower().split())))
            return scored[:max(1, int(len(items) * keep_ratio))]
        try:
            data = call_json(self.model,
                             "Select the indices of items relevant to the task. JSON {\"keep\":[0,2,...]}.",
                             f"TASK: {task}\nITEMS:\n" +
                             "\n".join(f"[{i}] {s[:300]}" for i, s in enumerate(items[:60])))
            keep = {int(i) for i in data.get("keep", []) if str(i).lstrip("-").isdigit()}
            return [s for i, s in enumerate(items) if i in keep] or items[:1]
        except Exception:
            return items[:max(1, int(len(items) * keep_ratio))]

    def run(self, task: str = "", items: list[str] | None = None, **kw: Any) -> PatternResult:
        return PatternResult(success=True,
                             output=self.filter(task, items or [], float(kw.get("ratio", 0.4))))


class SessionScopedContext:
    """P2-159 Session-Scoped Context Runtime — per-session context store."""

    name = "session_scoped_context"

    def __init__(self):
        self._sessions: dict[str, dict[str, Any]] = {}

    def set(self, session: str, key: str, value: Any) -> None:
        self._sessions.setdefault(session, {})[key] = value

    def get(self, session: str, key: str, default: Any = None) -> Any:
        return self._sessions.get(session, {}).get(key, default)

    def section(self, session: str, max_chars: int = 3000) -> str:
        return json.dumps(self._sessions.get(session, {}),
                          ensure_ascii=False, default=str)[:max_chars]

    def run(self, session: str = "default", op: str = "get", **kw: Any) -> PatternResult:
        if op == "set":
            self.set(session, str(kw.get("key", "k")), kw.get("value"))
        return PatternResult(success=True, output=self._sessions.get(session, {}))


class SurfaceScopedPrompt:
    """P2-173 Surface-Scoped System Prompt — different prompts per surface."""

    name = "surface_scoped_prompt"

    def __init__(self, base: str, surfaces: dict[str, str] | None = None):
        self.base = base
        self.surfaces = surfaces or {}

    def prompt(self, surface: str = "default") -> str:
        extra = self.surfaces.get(surface, "")
        return f"{self.base}\n\n{extra}".strip()

    def run(self, surface: str = "default", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.prompt(surface))


class LayeredConfigContext:
    """P2-103 Layered Configuration Context — defaults → project → session → call."""

    name = "layered_config"

    def __init__(self, layers: list[dict] | None = None):
        self.layers = layers or []

    def resolve(self, key: str, override: dict | None = None) -> Any:
        value = None
        for layer in self.layers:
            if key in layer:
                value = layer[key]
        if override and key in override:
            value = override[key]
        return value

    def merge(self, *dicts: dict) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for d in self.layers + list(dicts):
            out.update(d)
        return out

    def run(self, key: str = "", override: dict | None = None, **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.resolve(key, override))


class DynamicContextInjection:
    """P2-69 Dynamic Context Injection — inject fresh facts right before model call."""

    name = "dynamic_context_injection"

    def __init__(self, providers: dict[str, Callable[[], str]] | None = None):
        self.providers = providers or {}

    def build(self, sections: list[str] | None = None) -> str:
        parts = []
        for name in sections or list(self.providers):
            fn = self.providers.get(name)
            if fn:
                try:
                    text = fn()
                    if text:
                        parts.append(f"[{name}]\n{text}")
                except Exception:
                    continue
        return "\n\n".join(parts)

    def run(self, sections: list[str] | None = None, **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.build(sections))


class PromptCachePreserver:
    """P2-142 Prompt Caching — keep stable prefix byte-identical for provider cache."""

    name = "prompt_cache_preserver"

    def __init__(self, static_prefix: str, volatile_marker: str = "<<<DYNAMIC>>>"):
        self.static_prefix = static_prefix
        self.volatile_marker = volatile_marker

    def build_messages(self, dynamic_content: str) -> list[dict]:
        return [
            {"role": "system", "content": self.static_prefix},
            {"role": "user", "content": f"{self.volatile_marker}\n{dynamic_content}"},
        ]

    def cache_key(self, dynamic_content: str) -> str:
        return f"{hash(self.static_prefix)}:{hash(dynamic_content)}"

    def run(self, dynamic_content: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True,
                             output=self.build_messages(dynamic_content))


class ReasoningTokenFirewall:
    """P2-143 Reasoning-Token Firewall — strip thinking tags/hidden reasoning."""

    name = "reasoning_token_firewall"

    PATTERNS = [
        re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE),
        re.compile(r"<reasoning>.*?</reasoning>", re.DOTALL | re.IGNORECASE),
        re.compile(r"\[THINKING\].*?\[/THINKING\]", re.DOTALL | re.IGNORECASE),
        re.compile(r"^\s*(thinking|reasoning)\s*:.*$", re.MULTILINE | re.IGNORECASE),
    ]

    def sanitize(self, text: str) -> str:
        out = text
        for pat in self.PATTERNS:
            out = pat.sub("", out)
        return out.strip()

    def run(self, text: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.sanitize(text))


class ShellContextualizer:
    """P2-160 Shell Command Contextualization — annotate commands with intent."""

    name = "shell_contextualizer"

    def __init__(self, model: ModelProvider | None = None):
        self.model = model

    def annotate(self, command: str) -> str:
        if self.model:
            try:
                return call_text(self.model,
                                 "In <=15 words, state what this shell command does and any risk.",
                                 command)
            except Exception:
                pass
        verbs = {"rm": "delete", "git": "version control", "pip": "install python package",
                 "npm": "node package", "curl": "http request", "docker": "container op"}
        first = command.strip().split()[0] if command.strip() else ""
        return f"Runs '{first}' ({verbs.get(first, 'shell operation')})"

    def run(self, command: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.annotate(command))


class CodeGraphLookup:
    """P2-135 Precomputed Code Graph Lookup — symbol→file index, no LLM needed."""

    name = "code_graph_lookup"

    def __init__(self, workspace: Path | str):
        self.root = Path(workspace)
        self.index: dict[str, list[str]] = {}
        self._built = False

    def build(self, exts: tuple[str, ...] = (".py", ".ts", ".tsx", ".js", ".jsx", ".java")) -> None:
        import re as _re
        sym = _re.compile(r"(?:def|class|function|interface|type|const|let|var)\s+([A-Za-z_]\w*)")
        if not self.root.exists():
            return
        for p in self.root.rglob("*"):
            if p.suffix not in exts or "node_modules" in str(p) or ".git" in str(p):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = str(p.relative_to(self.root))
            for name in sym.findall(text):
                self.index.setdefault(name, []).append(rel)
        self._built = True

    def lookup(self, symbol: str) -> list[str]:
        if not self._built:
            self.build()
        return self.index.get(symbol, [])

    def search(self, query: str) -> dict[str, list[str]]:
        if not self._built:
            self.build()
        q = query.lower()
        return {k: v for k, v in self.index.items() if q in k.lower()}

    def run(self, symbol: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.lookup(symbol) or self.search(symbol))


class AbstractedCodeView:
    """P2-01 Abstracted Code Representation — signatures/APIs only for review."""

    name = "abstracted_code_view"

    def __init__(self, model: ModelProvider | None = None):
        self.model = model

    def abstract(self, code: str) -> str:
        if self.model:
            try:
                return call_text(self.model,
                                 "Extract the public API surface: signatures, types, docstrings. "
                                 "Omit implementation bodies. Output markdown.",
                                 code[:16000])
            except Exception:
                pass
        lines = []
        for ln in code.splitlines():
            s = ln.strip()
            if s.startswith(("def ", "class ", "function ", "interface ", "type ",
                             "public ", "private ", "export ", "async def ")):
                lines.append(s.split("{")[0].split(":")[0].strip())
        return "\n".join(lines[:200])

    def run(self, code: str = "", **kw: Any) -> PatternResult:
        return PatternResult(success=True, output=self.abstract(code))


class MergedCodeSkillModel:
    """P2-114 Merged Code-Language-Skill — code+skill+language in one artifact."""

    name = "merged_code_skill"

    def __init__(self, workspace: Path | str):
        self.dir = Path(workspace) / ".merged_skills"

    def save(self, skill_id: str, artifact: dict[str, Any]) -> str:
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / f"{skill_id}.json"
        p.write_text(json.dumps(artifact, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        return str(p)

    def load(self, skill_id: str) -> dict[str, Any] | None:
        p = self.dir / f"{skill_id}.json"
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def run(self, op: str = "load", skill_id: str = "", artifact: dict | None = None,
            **kw: Any) -> PatternResult:
        if op == "save" and artifact:
            return PatternResult(success=True, output=self.save(skill_id, artifact))
        return PatternResult(success=True, output=self.load(skill_id))
