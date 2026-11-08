"""Microphone in, speakers out."""

from __future__ import annotations

import logging

from echo.speech.audio import AudioClip
from echo.speech.stt.base import SpeechToText
from echo.speech.tts.base import TextToSpeech
from echo.speech.turn import looks_unfinished

log = logging.getLogger(__name__)

GAP_SECONDS = 0.3  # silence inserted between joined parts so words don't run together


def join_clips(first: AudioClip, second: AudioClip) -> AudioClip:
    gap = b"\x00" * int(first.sample_rate * GAP_SECONDS) * first.sample_width
    return AudioClip(first.data + gap + second.data, first.sample_rate, first.sample_width)


class VoiceInput:
    def __init__(self, recorder, stt: SpeechToText, continuation_wait: float = 4.0,
                 max_continuations: int = 3) -> None:
        self.recorder = recorder
        self.stt = stt
        self.continuation_wait = continuation_wait
        self.max_continuations = max_continuations

    def hear(self) -> str | None:
        clip = self.recorder.record()
        if clip is None:
            return None
        text = self.stt.transcribe(clip).strip()

        # Paused mid-sentence ("call Arjun and...")? Keep listening instead of answering.
        for _ in range(self.max_continuations):
            if self.continuation_wait <= 0 or not looks_unfinished(text):
                break
            print("(still listening...)")
            more = self.recorder.record(max_wait=self.continuation_wait, flush=False)
            if more is None:
                break  # they really were done
            clip = join_clips(clip, more)
            text = self.stt.transcribe(clip).strip()  # whole sentence, for better accuracy
            log.info("joined a continued sentence: %r", text)

        if text:
            print(f"You: {text}")
        return text


class VoiceOutput:
    def __init__(self, tts: TextToSpeech, assistant_name: str = "Echo") -> None:
        self.tts = tts
        self.name = assistant_name

    def say(self, text: str) -> None:
        print(f"{self.name}: {text}")
        self.tts.speak(text)
