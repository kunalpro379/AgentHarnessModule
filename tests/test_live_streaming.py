from __future__ import annotations

import asyncio

from API.routes import _execution_prompt, workflows_router
from API.schemas import RunAgentRequest
from Agents.Builder.builder import AgentVerseBuilder
from Agents.LLM.Model import current_model_stream_source, model_stream_callback
from Agents.LLM.OpenAiCompatibleModel import OpenAiCompatibleModel
from Agents.Storage.EventLog import EventLog
from Agents.Tools.Toolset import coding_tools
from Agents.Types.Messages import ModelResponse


def test_model_stream_callback_is_scoped_to_one_run(monkeypatch):
    model = OpenAiCompatibleModel(model="test-model")
    seen: list[tuple[str, str]] = []

    def fake_stream(payload, on_stream=None):
        assert on_stream is not None
        assert current_model_stream_source() == "coordinator"
        on_stream("content", "hello")
        return ModelResponse(text="hello")

    monkeypatch.setattr(model, "_request_stream", fake_stream)

    with model_stream_callback(
        lambda kind, text: seen.append((kind, text)),
        source="coordinator",
    ):
        assert model.complete([], []).text == "hello"

    assert seen == [("content", "hello")]
    assert current_model_stream_source() is None


def test_event_log_subscription_can_be_removed():
    log = EventLog()
    received = []
    unsubscribe = log.subscribe(received.append)

    log.append("UserMessage", 1, content="hello")
    unsubscribe()
    log.append("Final", 1, text="done")

    assert [event.type for event in received] == ["UserMessage"]


def test_workflow_catalog_discovers_registered_flows():
    router = workflows_router()
    endpoint = next(route.endpoint for route in router.routes if route.path == "/v1/workflows")

    result = asyncio.run(endpoint())

    workflow_ids = {workflow["id"] for workflow in result["workflows"]}
    assert {
        "content-generation",
        "order-support",
        "web-browsing",
        "coding-agent",
        "research",
    } <= workflow_ids


def test_auto_match_adds_registered_workflow_guidance():
    context = AgentVerseBuilder()._workflow_context()

    assert "choose the best match" in context
    assert "content-generation" in context
    assert "order-support" in context
    assert "web-browsing" in context
    assert "coding-agent" in context
    assert "research" in context


def test_full_tool_preset_registers_public_web_research_tools():
    tools = coding_tools("full")

    assert {"web_search", "fetch_url"} <= set(tools.names)


def test_stream_request_carries_agent_team_mode_and_prompt_guidance():
    request = RunAgentRequest(input="Research headphones", mode="team")
    prompt = _execution_prompt(request.input, request.mode, delegation_available=True)

    assert "run_deep_agents" in prompt
    assert "clear Markdown" in prompt
    assert "Do not spawn workers for simple requests" in prompt
    assert "briefly explain why" in prompt


def test_direct_mode_disables_delegation_guidance():
    prompt = _execution_prompt("Answer directly", "direct", delegation_available=True)

    assert "do not delegate or spawn other agents" in prompt

