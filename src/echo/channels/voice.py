"""Microphone in, speakers out."""

from __future__ import annotations

from echo.speech.stt.base import SpeechToText
from echo.speech.tts.base import TextToSpeech


class VoiceInput:
    def __init__(self, recorder, stt: SpeechToText) -> None:
        self.recorder = recorder
        self.stt = stt

    def hear(self) -> str | None:
        clip = self.recorder.record()
        if clip is None:
            return None
        text = self.stt.transcribe(clip).strip()
        if text:
            print(f"You: {text}")
        return text


class VoiceOutput:
    def __init__(self, tts: TextToSpeech, assistant_name: str = "Echo", keepalive=None) -> None:
        self.tts = tts
        self.name = assistant_name
        self.keepalive = keepalive  # held here so the silent stream lives as long as the voice

    def say(self, text: str) -> None:
        print(f"{self.name}: {text}")
        self.tts.speak(text)
