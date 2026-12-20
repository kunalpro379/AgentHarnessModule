from __future__ import annotations

import time
import uuid
from typing import Any

from Agents.Agents.Bidirectional.models.model import BidiModel, BidiSessionConfig
from Agents.Agents.Bidirectional.types.content import AudioDelta, BidiMessage
from Agents.Agents.Bidirectional.types.events import (
    AudioStreamEvent,
    BidiEvent,
    ConnectionStartEvent,
    ConnectionStopEvent,
    ResponseStartEvent,
    ResponseStopEvent,
    TextStreamEvent,
    TranscriptEvent,
    UsageEvent,
)


class LoopbackBidiModel(BidiModel):
    """Local echo model for development/testing without a realtime provider.

    Reflects sent text/audio back as assistant transcript + text deltas,
    and emits a short silent PCM tone as audio output.
    """

    name = "loopback_bidi"

    def __init__(self, config: BidiSessionConfig | None = None,
                 responder: Any = None):
        super().__init__(config)
        self.responder = responder
        self._queue: list[BidiEvent] = []
        self._pending_text = ""

    def connect(self) -> None:
        self.connected = True
        self.session_id = f"loop_{uuid.uuid4().hex[:8]}"
        self._queue.append(ConnectionStartEvent(
            connection_id=self.session_id,
            model=self.config.model or self.name))

    def send_text(self, text: str) -> None:
        self._pending_text = text
        self._respond(text)

    def send_audio(self, chunk: bytes, sample_rate: int = 24000,
                   channels: int = 1) -> None:
        self._respond(f"[audio:{len(chunk)}B@{sample_rate}Hz]")

    def send_tool_result(self, call_id: str, result: Any) -> None:
        self._queue.append(TranscriptEvent(BidiMessage(
            role="assistant", text=f"tool result: {str(result)[:200]}")))

    def _respond(self, text: str) -> None:
        rid = f"resp_{uuid.uuid4().hex[:6]}"
        self._queue.append(ResponseStartEvent(response_id=rid))
        if self.responder is not None:
            reply = self.responder(text)
        else:
            reply = f"Echo: {text}"
        mid = len(reply) // 2 or 1
        self._queue.append(TextStreamEvent(delta=reply[:mid], role="assistant"))
        self._queue.append(TextStreamEvent(delta=reply[mid:], role="assistant"))
        if "audio" in self.config.modalities:
            tone = self._tone_pcm(0.25)
            self._queue.append(AudioStreamEvent(AudioDelta(
                data=tone, sample_rate=self.config.sample_rate,
                channels=self.config.channels)))
        self._queue.append(TranscriptEvent(BidiMessage(
            role="assistant", text=reply)))
        self._queue.append(ResponseStopEvent(response_id=rid))
        self._queue.append(UsageEvent(prompt_tokens=len(text) // 4,
                                      completion_tokens=len(reply) // 4))

    @staticmethod
    def _tone_pcm(seconds: float, rate: int = 24000) -> bytes:
        import math
        import struct
        n = int(seconds * rate)
        return b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(n))

    def poll_events(self, timeout: float = 0.05) -> list[BidiEvent]:
        if not self._queue:
            time.sleep(min(timeout, 0.01))
            return []
        batch = self._queue
        self._queue = []
        return batch

    def interrupt(self) -> None:
        self._queue.clear()
        self._queue.append(ResponseStopEvent(reason="interrupted"))

    def close(self) -> None:
        self.connected = False
        self._queue.append(ConnectionStopEvent(reason="closed"))
