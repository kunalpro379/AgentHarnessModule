from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

SpeakerFn = Callable[[bytes, dict[str, Any]], None]
MicFn = Callable[[], bytes | None]


class ConsoleIO:
    """Console-based bidi IO: speaker callback + optional mic polling thread."""

    def __init__(self, speaker: SpeakerFn | None = None,
                 mic: MicFn | None = None,
                 barge_in_key: str = "\x1b"):
        self.speaker = speaker or self._default_speaker
        self.mic = mic
        self.barge_in_key = barge_in_key
        self._mic_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.on_barge_in: Callable[[], None] | None = None
        self.captured_audio: list[bytes] = []

    @staticmethod
    def _default_speaker(data: bytes, meta: dict[str, Any]) -> None:
        n = meta.get("samples", len(data) // 2)
        sys.stdout.write(f"\r[audio out: {n} samples, {len(data)}B]   ")
        sys.stdout.flush()

    def play_audio(self, data: bytes, **meta: Any) -> None:
        try:
            self.speaker(data, meta)
        except Exception as exc:
            logger.debug("speaker failed: %s", exc)

    def start_mic(self, on_chunk: Callable[[bytes], None],
                  interval: float = 0.1) -> None:
        if self.mic is None:
            return
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.is_set():
                try:
                    chunk = self.mic()
                except Exception:
                    chunk = None
                if chunk:
                    self.captured_audio.append(chunk)
                    on_chunk(chunk)
                time.sleep(interval)

        self._mic_thread = threading.Thread(target=_loop, daemon=True)
        self._mic_thread.start()

    def stop_mic(self) -> None:
        self._stop.set()
        if self._mic_thread:
            self._mic_thread.join(timeout=1.0)
            self._mic_thread = None

    def close(self) -> None:
        self.stop_mic()
