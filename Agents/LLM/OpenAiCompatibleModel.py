from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from Agents.Types.Messages import ModelError, ModelResponse, Usage
from .Model import ModelProvider, current_model_stream_callback, with_retries
from .ResponseParsing import parse_openai_tool_calls, response_from_text


class OpenAiCompatibleModel(ModelProvider):
    name = "openai"

    def __init__(self, model: str | None = None, base_url: str | None = None,
                 api_key: str | None = None, max_tokens: int = 4096,
                 temperature: float = 0.0, timeout: float = 120.0,
                 extra_payload: dict[str, Any] | None = None):
        self.model = model or os.environ.get("HARNESS_MODEL", "")
        if not self.model:
            raise ModelError("no model name: pass model= or set HARNESS_MODEL")
        self.base_url = (base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.timeout = timeout
        self.extra_payload = dict(extra_payload or {})
        self.last_usage = Usage()
        self.last_latency_s = 0.0
        self.on_stream: Any = None

    def _chat_completions_url(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        import time
        req = urllib.request.Request(
            self._chat_completions_url(),
            data=json.dumps(payload).encode(),
            headers=self._headers(), method="POST")
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:500]
            transient = e.code in (408, 409, 425, 429, 500, 502, 503, 504)
            raise ModelError(f"HTTP {e.code}: {body}", transient=transient) from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ModelError(f"connection error: {e}", transient=True) from e
        self.last_latency_s = time.perf_counter() - t0
        return data

    def _request_stream(self, payload: dict[str, Any], on_stream: Any = None) -> ModelResponse:
        import time
        stream_payload = dict(payload)
        stream_payload["stream"] = True
        req = urllib.request.Request(
            self._chat_completions_url(),
            data=json.dumps(stream_payload).encode(),
            headers=self._headers(),
            method="POST"
        )
        t0 = time.perf_counter()
        full_text = []
        full_reasoning = []
        tool_calls_map = {}
        usage = Usage()
        in_think_tag = False

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    if line == "data: [DONE]":
                        break
                    json_str = line[5:].strip()
                    try:
                        chunk = json.loads(json_str)
                    except Exception:
                        continue

                    choices = chunk.get("choices") or []
                    if not choices:
                        if "usage" in chunk and chunk["usage"]:
                            u = chunk["usage"]
                            usage = Usage(int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)))
                        continue

                    delta = choices[0].get("delta") or {}

                    # 1. Native reasoning tokens (NVIDIA Nemotron / DeepSeek)
                    reasoning_chunk = delta.get("reasoning_content") or delta.get("reasoning")
                    if reasoning_chunk:
                        full_reasoning.append(reasoning_chunk)
                        if on_stream:
                            try:
                                on_stream("reasoning", reasoning_chunk)
                            except Exception:
                                pass

                    # 2. Content tokens (handling potential <think> ... </think> tags)
                    content_chunk = delta.get("content")
                    if content_chunk:
                        if "<think>" in content_chunk:
                            parts = content_chunk.split("<think>")
                            if parts[0] and on_stream:
                                on_stream("content", parts[0])
                            in_think_tag = True
                            rest = parts[1]
                            if "</think>" in rest:
                                think_parts = rest.split("</think>")
                                full_reasoning.append(think_parts[0])
                                if on_stream:
                                    on_stream("reasoning", think_parts[0])
                                in_think_tag = False
                                if think_parts[1]:
                                    full_text.append(think_parts[1])
                                    if on_stream:
                                        on_stream("content", think_parts[1])
                            else:
                                full_reasoning.append(rest)
                                if on_stream:
                                    on_stream("reasoning", rest)
                        elif "</think>" in content_chunk:
                            think_parts = content_chunk.split("</think>")
                            full_reasoning.append(think_parts[0])
                            if on_stream:
                                on_stream("reasoning", think_parts[0])
                            in_think_tag = False
                            if think_parts[1]:
                                full_text.append(think_parts[1])
                                if on_stream:
                                    on_stream("content", think_parts[1])
                        elif in_think_tag:
                            full_reasoning.append(content_chunk)
                            if on_stream:
                                on_stream("reasoning", content_chunk)
                        else:
                            full_text.append(content_chunk)
                            if on_stream:
                                try:
                                    on_stream("content", content_chunk)
                                except Exception:
                                    pass

                    # 3. Tool calls accumulation
                    if "tool_calls" in delta and delta["tool_calls"]:
                        for tc_delta in delta["tool_calls"]:
                            idx = tc_delta.get("index", 0)
                            if idx not in tool_calls_map:
                                tool_calls_map[idx] = {
                                    "id": tc_delta.get("id", f"call_{idx}"),
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""}
                                }
                            if "id" in tc_delta and tc_delta["id"]:
                                tool_calls_map[idx]["id"] = tc_delta["id"]
                            fn = tc_delta.get("function") or {}
                            if "name" in fn and fn["name"]:
                                tool_calls_map[idx]["function"]["name"] += fn["name"]
                            if "arguments" in fn and fn["arguments"]:
                                tool_calls_map[idx]["function"]["arguments"] += fn["arguments"]

        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:500]
            transient = e.code in (408, 409, 425, 429, 500, 502, 503, 504)
            raise ModelError(f"HTTP {e.code}: {body}", transient=transient) from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ModelError(f"connection error: {e}", transient=True) from e

        self.last_latency_s = time.perf_counter() - t0
        self.last_usage = usage

        raw_calls = list(tool_calls_map.values())
        calls = []
        errors = []
        if raw_calls:
            from .ResponseParsing import parse_openai_tool_calls
            calls, errors = parse_openai_tool_calls(raw_calls)

        combined_text = "".join(full_text)
        combined_reasoning = "".join(full_reasoning)
        resp = ModelResponse(text=combined_text, tool_calls=calls, parse_errors=errors, usage=usage)
        if combined_reasoning:
            resp.raw = combined_reasoning
        return resp

    def complete(self, messages: list[Any], tools: list[dict], on_stream: Any = None) -> ModelResponse:
        serialized_messages = [
            m.to_dict() if hasattr(m, "to_dict") else m for m in messages
        ]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": serialized_messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            **self.extra_payload,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        stream_cb = (
            current_model_stream_callback()
            or on_stream
            or getattr(self, "on_stream", None)
        )

        def call() -> ModelResponse:
            if stream_cb:
                return self._request_stream(payload, stream_cb)
            data = self._request(payload)
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            usage_raw = data.get("usage") or {}
            usage = Usage(int(usage_raw.get("prompt_tokens", 0)),
                          int(usage_raw.get("completion_tokens", 0)))
            self.last_usage = usage
            text = msg.get("content") or ""
            reasoning = msg.get("reasoning_content") or choice.get("reasoning_content") or ""
            raw_calls = msg.get("tool_calls") or []
            if raw_calls:
                calls, errors = parse_openai_tool_calls(raw_calls)
                resp = ModelResponse(text=text, tool_calls=calls,
                                     parse_errors=errors, usage=usage)
                if not calls and not errors:
                    resp.text = text
                if reasoning:
                    resp.raw = reasoning
                return resp
            resp = response_from_text(text, usage)
            if reasoning:
                resp.raw = reasoning
            return resp

        return with_retries(call)
