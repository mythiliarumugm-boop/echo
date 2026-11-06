"""Speech-to-text providers. Add new ones (Whisper, Deepgram, ...) next to google.py."""

from echo.speech.stt.base import SpeechToText

__all__ = ["SpeechToText"]
