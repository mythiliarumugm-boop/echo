"""Windows SAPI voice that can be stopped mid-sentence (same voices as pyttsx3).

Speaks asynchronously and waits in short steps, so another thread (the hotkey) can
call `stop()` and Echo falls silent at once. Falls back to pyttsx3 if SAPI can't start.
"""

from __future__ import annotations

import threading
from typing import Any

SVSF_ASYNC = 1
SVSF_PURGE = 2


class SapiTextToSpeech:
    def __init__(self, rate: int = 175, voice: Any | None = None) -> None:
        if voice is None:
            import win32com.client

            voice = win32com.client.Dispatch("SAPI.SpVoice")
        self.voice = voice
        # pyttsx3 "rate" is words per minute (~200 normal); SAPI uses -10..10 (0 normal).
        self.voice.Rate = max(-10, min(10, round((rate - 200) / 15)))
        self._stop = threading.Event()
        self.speaking = False

    def speak(self, text: str) -> None:
        self._stop.clear()
        self.speaking = True
        try:
            self.voice.Speak(text, SVSF_ASYNC)
            while not self.voice.WaitUntilDone(100):   # 100 ms steps: stop() is noticed fast
                if self._stop.is_set():
                    self.voice.Speak("", SVSF_ASYNC | SVSF_PURGE)  # cut the current sentence
                    break
        finally:
            self.speaking = False

    def stop(self) -> None:
        self._stop.set()
