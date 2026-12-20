from __future__ import annotations

import json
from typing import Any, Callable

from Agents.Agents.DesignPatterns._base import (
    PatternResult, call_json, call_text, now_ms,
)
from Agents.LLM.Model import ModelProvider

RouteFn = Callable[[str, dict[str, Any]], Any]


class IntentRouter:
    """C2 Routing — classify the request, dispatch to the right handler."""

    name = "intent_router"

    CLASSIFY_SYSTEM = (
        "Classify the request into exactly one route. Routes:\n{routes}\n"
        "Respond with JSON: {{\"route\": \"<name>\", \"confidence\": 0-1, "
        "\"reason\": \"...\"}}. If unsure use route 'default'."
    )

    def __init__(self, model: ModelProvider,
                 routes: dict[str, dict] | None = None,
                 handlers: dict[str, RouteFn] | None = None,
                 default_route: str = "default"):
        self.model = model
        self.routes = routes or {}
        self.handlers = handlers or {}
        self.default_route = default_route

    def classify(self, task: str) -> dict[str, Any]:
        route_doc = "\n".join(
            f"- {name}: {r.get('description', '')}"
            for name, r in self.routes.items()
        ) or "- default: general handling"
        try:
            data = call_json(
                self.model,
                self.CLASSIFY_SYSTEM.format(routes=route_doc),
                task,
            )
        except Exception:
            return {"route": self.default_route, "confidence": 0.0,
                    "reason": "classification failed"}
        route = str(data.get("route", self.default_route))
        if route not in self.routes and route != self.default_route:
            route = self.default_route
        return {"route": route,
                "confidence": data.get("confidence", 0.5),
                "reason": str(data.get("reason", ""))[:300]}

    def run(self, task: str, **kwargs: Any) -> PatternResult:
        decision = self.classify(task)
        steps = [{"kind": "classify", **decision, "ts": now_ms()}]
        route = decision["route"]

        handler = self.handlers.get(route) or self.handlers.get(self.default_route)
        if handler is None:
            try:
                prompt = self.routes.get(route, {}).get(
                    "system", "Handle the request directly and completely.")
                output = call_text(self.model, prompt, task)
            except Exception as exc:
                return PatternResult(success=False, error=str(exc), steps=steps)
        else:
            try:
                output = handler(task, {"route": route, "decision": decision})
            except Exception as exc:
                return PatternResult(success=False, error=str(exc), steps=steps)

        steps.append({"kind": "dispatch", "route": route, "ts": now_ms()})
        return PatternResult(success=True, output=output, steps=steps,
                             metadata={"route": route,
                                       "confidence": decision["confidence"]})
