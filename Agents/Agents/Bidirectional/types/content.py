from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant"]
AudioFormat = Literal["pcm", "wav", "opus", "mp3"]
AudioChannel = Literal[1, 2]

_VALID_ROLES = ("user", "assistant")


def normalize_role(role: Any, default: Role = "user") -> Role:
    normalized = role.strip().lower() if isinstance(role, str) else None
    if normalized not in _VALID_ROLES:
        return default
    return normalized  # type: ignore[return-value]


@dataclass
class BidiMessage:
    role: Role
    text: str = ""
    audio: bytes | None = None
    audio_format: AudioFormat = "pcm"
    interrupted: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class AudioDelta:
    data: bytes
    format: AudioFormat = "pcm"
    sample_rate: int = 24000
    channels: AudioChannel = 1
    is_final: bool = False
