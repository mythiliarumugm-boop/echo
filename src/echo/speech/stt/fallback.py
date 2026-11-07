"""Try several speech-to-text engines in order; the first that works wins."""

from __future__ import annotations

import logging

from echo.errors import SpeechServiceError
from echo.speech.audio import AudioClip
from echo.speech.stt.base import SpeechToText

log = logging.getLogger(__name__)


class FallbackSpeechToText:
    def __init__(self, engines: list[tuple[str, SpeechToText]]) -> None:
        if not engines:
            raise ValueError("FallbackSpeechToText needs at least one engine")
        self.engines = engines

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.engines]

    def transcribe(self, clip: AudioClip) -> str:
        last_error: SpeechServiceError | None = None
        for name, engine in self.engines:
            try:
                return engine.transcribe(clip)
            except SpeechServiceError as exc:
                log.warning("STT engine %s failed, trying next: %s", name, exc)
                last_error = exc
        raise SpeechServiceError(
            "I can't reach any speech recognition service right now."
        ) from last_error
