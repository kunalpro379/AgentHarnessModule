from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal

AudioFormat = Literal["pcm", "wav", "opus", "mp3"]


@dataclass
class AudioChunk:
    data: bytes
    format: AudioFormat = "pcm"
    sample_rate: int = 24000
    channels: int = 1

    @property
    def duration_ms(self) -> float:
        if self.format != "pcm" or not self.data:
            return 0.0
        bytes_per_sample = 2 * max(1, self.channels)
        return len(self.data) / bytes_per_sample / self.sample_rate * 1000.0


class AudioBuffer:
    """Collects streamed PCM audio with a simple level meter."""

    def __init__(self, sample_rate: int = 24000, channels: int = 1):
        self.sample_rate = sample_rate
        self.channels = channels
        self._chunks: list[bytes] = []
        self._level = 0.0
        self.interrupted = False

    def push(self, chunk: AudioChunk) -> None:
        self._chunks.append(chunk.data)
        self._level = self._compute_level(chunk.data)

    def _compute_level(self, data: bytes) -> float:
        if len(data) < 2:
            return 0.0
        samples = struct.unpack(f"<{len(data)//2}h", data[: len(data) // 2 * 2])
        if not samples:
            return 0.0
        peak = max(abs(s) for s in samples[:: max(1, len(samples) // 256)])
        return min(1.0, peak / 32768.0)

    @property
    def level(self) -> float:
        return self._level

    def bytes(self) -> bytes:
        return b"".join(self._chunks)

    def clear(self) -> None:
        self._chunks.clear()
        self._level = 0.0

    def finalize(self, fmt: AudioFormat = "wav") -> bytes:
        pcm = self.bytes()
        if fmt == "pcm" or not pcm:
            return pcm
        if fmt == "wav":
            return _wrap_wav(pcm, self.sample_rate, self.channels)
        return pcm


def _wrap_wav(pcm: bytes, sample_rate: int, channels: int) -> bytes:
    bits = 16
    byte_rate = sample_rate * channels * bits // 8
    block_align = channels * bits // 8
    data_size = len(pcm)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_size, b"WAVE",
        b"fmt ", 16, 1, channels, sample_rate,
        byte_rate, block_align, bits,
        b"data", data_size,
    )
    return header + pcm


class AudioProcessor:
    """Utility helpers for inbound/outbound audio normalization."""

    @staticmethod
    def is_speech_level(level: float, threshold: float = 0.02) -> bool:
        return level >= threshold

    @staticmethod
    def resample_placeholder(chunk: AudioChunk,
                            target_rate: int) -> AudioChunk:
        if chunk.sample_rate == target_rate:
            return chunk
        return AudioChunk(data=chunk.data, format=chunk.format,
                          sample_rate=target_rate, channels=chunk.channels)
