from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.Agents.EventLoops.events import (
    LoopEvent,
    LoopMetrics,
    ModelCallEvent,
    ModelResponseEvent,
    StartEvent,
    StopEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from Agents.Agents.EventLoops.retry import ModelRetryStrategy
from Agents.LLM.Model import ModelProvider, with_retries
from Agents.Tools.BaseTool import ToolContext
from Agents.Types.Messages import Message, ModelError, ModelResponse, ToolCall

EventHandler = Callable[[LoopEvent], None]
HookFn = Callable[[dict[str, Any]], Any]


@dataclass
class LoopResult:
    success: bool
    output: str = ""
    messages: list[dict] = field(default_factory=list)
    metrics: LoopMetrics = field(default_factory=LoopMetrics)
    error: str = ""


class EventLoop:
    """Synchronous model<->tool event loop with hooks, steering and metrics."""

    def __init__(self, model: ModelProvider,
                 tools: Any | None = None,
                 executor: Callable[[ToolCall], Any] | None = None,
                 tool_context: ToolContext | None = None,
                 max_steps: int = 20,
                 system_prompt: str = "",
                 retry: ModelRetryStrategy | None = None,
                 on_event: EventHandler | None = None):
        self.model = model
        self.tools = tools
        self.executor = executor
        self.tool_context = tool_context
        self.max_steps = max(1, max_steps)
        self.system_prompt = system_prompt
        self.retry = retry or ModelRetryStrategy()
        self.on_event = on_event or (lambda e: None)
        self.before_model: list[HookFn] = []
        self.after_model: list[HookFn] = []
        self.before_tool: list[HookFn] = []
        self.after_tool: list[HookFn] = []
        self.steering: list[Callable[[str, Any], str]] = []
        self.metrics = LoopMetrics(started_at=time.time())

    def _emit(self, event: LoopEvent) -> None:
        try:
            self.on_event(event)
        except Exception:
            pass

    def _call_model(self, messages: list[dict]) -> ModelResponse:
        tools_arg = self.tools.schemas() if self.tools is not None and hasattr(self.tools, "schemas") else []
        def _once() -> ModelResponse:
            return self.model.complete(messages, tools_arg)
        try:
            return self.retry.run(_once, on_throttle=lambda e: self._emit(e))
        except Exception:
            return with_retries(_once)

    def _run_tool(self, call: ToolCall) -> str:
        for hook in self.before_tool:
            res = hook({"call": call, "phase": "before"})
            if isinstance(res, dict) and res.get("cancel"):
                return f"cancelled: {res.get('reason', '')}"
        try:
            if self.executor is not None:
                out = self.executor(call)
            elif self.tools is not None and hasattr(self.tools, "execute"):
                out = self.tools.execute(call, self.tool_context)
            else:
                out = f"error: no tool executor for {call.name}"
            content = getattr(out, "content", None) or (out if isinstance(out, str) else str(out))
        except Exception as exc:
            content = f"tool error: {exc}"
        for hook in self.after_tool:
            try:
                hook({"call": call, "result": str(content)[:2000], "phase": "after"})
            except Exception:
                pass
        return str(content)

    def run(self, task: str, history: list[dict] | None = None,
            **kwargs: Any) -> LoopResult:
        messages: list[dict] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.extend(history or [])
        messages.append({"role": "user", "content": task})

        self.metrics = LoopMetrics(started_at=time.time())
        self._emit(StartEvent(task=task[:500]))

        for step in range(1, self.max_steps + 1):
            for hook in self.before_model:
                try:
                    hook({"messages": messages, "step": step, "phase": "before"})
                except Exception:
                    pass

            self._emit(ModelCallEvent(step=step))
            try:
                response = self._call_model(messages)
            except Exception as exc:
                self.metrics.ended_at = time.time()
                self._emit(StopEvent(reason="model_error", error=str(exc)))
                return LoopResult(success=False, messages=messages,
                                  metrics=self.metrics, error=str(exc))

            self.metrics.model_calls += 1
            if response.usage:
                self.metrics.tokens_prompt += response.usage.prompt_tokens
                self.metrics.tokens_completion += response.usage.completion_tokens
            self._emit(ModelResponseEvent(step=step, text=(response.text or "")[:500],
                                          tool_calls=[c.name for c in response.tool_calls]))

            for hook in self.after_model:
                try:
                    res = hook({"response": response, "messages": messages,
                                "step": step, "phase": "after"})
                    if isinstance(res, dict) and res.get("retry"):
                        messages.append({"role": "user",
                                         "content": res.get("guidance", "Please retry.")})
                        continue
                except Exception:
                    pass

            guided = False
            for steer in self.steering:
                try:
                    verdict = steer(response.text or "", {"step": step})
                except Exception:
                    continue
                if verdict and verdict != "proceed":
                    messages.append({"role": "user", "content": verdict})
                    guided = True
                    break
            if guided:
                continue

            if response.final or not response.tool_calls:
                messages.append({"role": "assistant", "content": response.text or ""})
                self.metrics.ended_at = time.time()
                self._emit(StopEvent(reason="final", step=step))
                return LoopResult(success=True, output=response.text or "",
                                  messages=messages, metrics=self.metrics)

            messages.append(response.to_message().to_dict())
            for call in response.tool_calls:
                self._emit(ToolCallEvent(step=step, name=call.name,
                                         arguments=call.arguments))
                result = self._run_tool(call)
                self.metrics.tool_calls += 1
                self._emit(ToolResultEvent(step=step, name=call.name,
                                           result=result[:500]))
                messages.append({"role": "tool", "tool_call_id": call.id or call.name,
                                 "name": call.name, "content": result[:8000]})

        self.metrics.ended_at = time.time()
        self._emit(StopEvent(reason="max_steps", steps=self.max_steps))
        return LoopResult(success=False, messages=messages, metrics=self.metrics,
                          error=f"max_steps ({self.max_steps}) reached")

    @classmethod
    def from_harness(cls, harness: Any, **kwargs: Any) -> "EventLoop":
        """Bind an EventLoop to an existing Harness instance's primitives."""
        kwargs.setdefault("model", harness.model)
        kwargs.setdefault("tools", getattr(harness, "tools", None))
        kwargs.setdefault("tool_context", getattr(harness, "ctx", None))
        cfg = getattr(harness, "config", None)
        if "max_steps" not in kwargs and cfg is not None:
            kwargs["max_steps"] = getattr(cfg, "max_steps", 20) or 20
        if "system_prompt" not in kwargs:
            builder = getattr(harness, "builder", None)
            kwargs["system_prompt"] = getattr(builder, "system", "") or ""
        loop = cls(**kwargs)
        log = getattr(harness, "log", None)
        if log is not None:
            def _to_log(event: LoopEvent) -> None:
                try:
                    log.append(f"Loop:{event.kind}", 0, **event.data)
                except Exception:
                    pass
            prev = loop.on_event
            loop.on_event = lambda e: (_to_log(e), prev(e))
        return loop
