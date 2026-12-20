from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from Agents.Agents.Bidirectional.types.content import BidiMessage
from Agents.Agents.Bidirectional.types.events import BidiEvent

ToolExecutor = Callable[[str, dict[str, Any]], Any]


@dataclass
class BidiSessionConfig:
    model: str = ""
    voice: str = "alloy"
    sample_rate: int = 24000
    channels: int = 1
    modalities: list[str] = field(default_factory=lambda: ["text", "audio"])
    turn_detection: bool = True
    system_prompt: str = ""
    max_tool_calls_per_turn: int = 4
    extra: dict[str, Any] = field(default_factory=dict)


class BidiModel:
    """Abstract bidirectional streaming model (OpenAI Realtime / Google Live /
    Bedrock style providers subclass this). Synchronous polling interface."""

    name: str = "bidi_base"

    def __init__(self, config: BidiSessionConfig | None = None):
        self.config = config or BidiSessionConfig()
        self.connected = False
        self.session_id = ""

    def connect(self) -> None:
        raise NotImplementedError

    def send_text(self, text: str) -> None:
        raise NotImplementedError

    def send_audio(self, chunk: bytes, sample_rate: int = 24000,
                   channels: int = 1) -> None:
        raise NotImplementedError

    def send_tool_result(self, call_id: str, result: Any) -> None:
        raise NotImplementedError

    def poll_events(self, timeout: float = 0.05) -> list[BidiEvent]:
        """Return newly arrived model events (non-blocking-ish)."""
        raise NotImplementedError

    def interrupt(self) -> None:
        """Barge-in: ask provider to stop current generation."""
        raise NotImplementedError

    def close(self) -> None:
        self.connected = False
