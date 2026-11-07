"""Google Web Speech API via the SpeechRecognition package (free, needs internet)."""

from __future__ import annotations

import speech_recognition as sr

from echo.errors import SpeechServiceError
from echo.speech.audio import AudioClip


class GoogleSpeechToText:
    service = "Google speech recognition"
    as_backup = "Google speech recognition"
    def __init__(self, language: str = "en-US") -> None:
        self.language = language
        self._recognizer = sr.Recognizer()

    def transcribe(self, clip: AudioClip) -> str:
        audio = sr.AudioData(clip.data, clip.sample_rate, clip.sample_width)
        try:
            return self._recognizer.recognize_google(audio, language=self.language)
        except sr.UnknownValueError:
            return ""
        except sr.RequestError as exc:
            raise SpeechServiceError(
                "I can't reach the speech service. Please check your internet connection."
            ) from exc
