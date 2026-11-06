from __future__ import annotations

from typing import Protocol

from echo.speech.audio import AudioClip


class SpeechToText(Protocol):
    def transcribe(self, clip: AudioClip) -> str:
        """Return the recognised text, or '' if the speech was unintelligible.

        Raise echo.errors.SpeechServiceError if the service itself is unreachable.
        """
        ...
