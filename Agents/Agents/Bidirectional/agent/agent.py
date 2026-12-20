from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Callable

from Agents.Agents.Bidirectional.io.console import ConsoleIO
from Agents.Agents.Bidirectional.models.model import (
    BidiModel,
    BidiSessionConfig,
    ToolExecutor,
)
from Agents.Agents.Bidirectional.types.content import AudioDelta, BidiMessage
from Agents.Agents.Bidirectional.types.events import (
    AudioStreamEvent,
    BargeInEvent,
    BidiEvent,
    ConnectionStartEvent,
    ConnectionStopEvent,
    ErrorEvent,
    TextStreamEvent,
    ToolUseGroupEvent,
    TranscriptEvent,
)

logger = logging.getLogger(__name__)

EventCallback = Callable[[BidiEvent], None]


class BidiAgent:
    """Real-time bidirectional agent: persistent session, barge-in, tools.

    Wraps a BidiModel provider. Text turns and audio chunks are sent to the
    model; incoming events are drained via run_iteration()/drain_events() and
    dispatched to on_event. Tool calls in ToolUseGroupEvent are executed via
    the configured executor and results sent back to the model.
    """

    def __init__(self, model: BidiModel,
                 io: ConsoleIO | None = None,
                 tools: dict[str, ToolExecutor] | None = None,
                 config: BidiSessionConfig | None = None,
                 on_event: EventCallback | None = None):
        self.model = model
        self.config = config or model.config
        self.io = io or ConsoleIO()
        self.tools = tools or {}
        self.on_event = on_event or (lambda e: None)
        self.session_id = ""
        self.history: list[BidiMessage] = []
        self._text_buf = ""
        self._audio_buf = bytearray()
        self._audio_meta: dict[str, Any] = {}
        self._current_response = ""
        self._tool_calls_this_turn = 0
        self.running = False

    def _emit(self, event: BidiEvent) -> None:
        try:
            self.on_event(event)
        except Exception:
            pass

    def connect(self) -> None:
        if not self.model.connected:
            self.model.connect()
        self.session_id = getattr(self.model, "session_id", "") or uuid.uuid4().hex[:8]
        self.running = True
        self._emit(ConnectionStartEvent(connection_id=self.session_id,
                                        model=self.config.model or self.model.name))

    def send_text(self, text: str) -> None:
        self.history.append(BidiMessage(role="user", text=text))
        self.model.send_text(text)

    def send_audio(self, data: bytes, sample_rate: int = 24000,
                   channels: int = 1) -> None:
        self.model.send_audio(data, sample_rate, channels)

    def interrupt(self) -> None:
        """User barged in — stop model playback and clear buffers."""
        self.model.interrupt()
        self._audio_buf.clear()
        self._emit(BargeInEvent())

    def _handle_tool_calls(self, calls: list[dict[str, Any]]) -> None:
        for call in calls[: self.config.max_tool_calls_per_turn]:
            name = str(call.get("name", ""))
            args = call.get("arguments") or call.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            call_id = str(call.get("id") or call.get("call_id") or name)
            fn = self.tools.get(name)
            try:
                result = fn(args) if fn else f"error: no tool {name}"
            except Exception as exc:
                result = f"tool error: {exc}"
            self.model.send_tool_result(call_id, result)
            self._emit(TranscriptEvent(BidiMessage(
                role="assistant",
                text=f"[tool {name}] {str(result)[:300]}")))

    def _dispatch(self, event: BidiEvent) -> None:
        if isinstance(event, TextStreamEvent):
            self._current_response += event.data.get("delta", "")
        elif isinstance(event, AudioStreamEvent):
            delta: AudioDelta = event.data["delta"]
            self._audio_buf.extend(delta.data)
            self.io.play_audio(delta.data, sample_rate=delta.sample_rate,
                               channels=delta.channels)
        elif isinstance(event, TranscriptEvent):
            msg: BidiMessage = event.data["message"]
            if msg.role == "assistant" and msg.text:
                self.history.append(msg)
        elif isinstance(event, ToolUseGroupEvent):
            self._handle_tool_calls(event.data.get("tool_calls") or [])
        elif isinstance(event, ConnectionStopEvent):
            self.running = False
        self._emit(event)

    def poll_once(self, timeout: float = 0.05) -> list[BidiEvent]:
        events = self.model.poll_events(timeout)
        for e in events:
            self._dispatch(e)
        return events

    def run_iteration(self, timeout: float = 0.05,
                      max_polls: int = 1) -> list[BidiEvent]:
        collected: list[BidiEvent] = []
        for _ in range(max_polls):
            collected.extend(self.poll_once(timeout))
        return collected

    def wait_idle(self, idle_seconds: float = 2.0,
                  poll_interval: float = 0.05) -> None:
        deadline = time.time() + idle_seconds
        while time.time() < deadline and self.running:
            events = self.poll_once(poll_interval)
            if events:
                deadline = time.time() + idle_seconds

    def close(self) -> None:
        self.model.close()
        self.running = False
        self._emit(ConnectionStopEvent(reason="agent closed"))
        self.io.close()

    @property
    def transcript(self) -> str:
        return "\n".join(f"{m.role}: {m.text}" for m in self.history)
