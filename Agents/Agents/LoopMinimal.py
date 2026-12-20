from __future__ import annotations

from typing import Any, Callable

from Agents.Types.Messages import ModelResponse


def run_minimal(model: Any, tools: dict[str, Callable[..., str]], task: str) -> list[dict]:
    context = [{"role": "user", "content": task}]
    while True:
        response = model.complete(context, tools=[])
        if isinstance(response, ModelResponse):
            context.append(response.to_dict())
            if response.final:
                break
            for call in response.tool_calls:
                result = tools[call.name](**call.arguments)
                context.append({"role": "tool", "tool_call_id": call.id,
                                "content": str(result)})
        else:
            context.append({"role": "assistant", "content": str(response)})
            break
    return context
