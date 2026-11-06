"""Offline TTS using the voices installed in Windows (SAPI5) via pyttsx3."""

from __future__ import annotations

import pyttsx3


class Pyttsx3TextToSpeech:
    def __init__(self, rate: int = 175) -> None:
        self.rate = rate

    def speak(self, text: str) -> None:
        # A fresh engine per utterance avoids a known pyttsx3 hang on Windows
        # where runAndWait() never returns on the second call.
        engine = pyttsx3.init()
        engine.setProperty("rate", self.rate)
        engine.say(text)
        engine.runAndWait()
        engine.stop()
