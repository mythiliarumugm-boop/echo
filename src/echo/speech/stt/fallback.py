"""Try several speech-to-text engines in order; the first that works wins."""

from __future__ import annotations

import logging

from echo.core.notices import ServiceNotices
from echo.errors import SpeechServiceError
from echo.speech.audio import AudioClip
from echo.speech.stt.base import SpeechToText

log = logging.getLogger(__name__)


class FallbackSpeechToText:
    def __init__(self, engines: list[tuple[str, SpeechToText]],
                 notices: ServiceNotices | None = None) -> None:
        if not engines:
            raise ValueError("FallbackSpeechToText needs at least one engine")
        self.engines = engines
        self.notices = notices

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.engines]

    def transcribe(self, clip: AudioClip) -> str:
        last_error: SpeechServiceError | None = None
        for i, (name, engine) in enumerate(self.engines):
            try:
                return engine.transcribe(clip)
            except SpeechServiceError as exc:
                last_error = exc
                nxt = self.engines[i + 1][1] if i + 1 < len(self.engines) else None
                backup = getattr(nxt, "as_backup", None) if nxt is not None else None
                if self.notices is not None:
                    self.notices.report_failure(getattr(engine, "service", name), exc, backup)
                else:
                    log.warning("STT engine %s failed, trying next: %s", name, exc)
        raise SpeechServiceError(
            "I can't reach any speech recognition service right now."
        ) from last_error
