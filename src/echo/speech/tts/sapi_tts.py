"""Windows SAPI voice that can be stopped mid-sentence (same voices as pyttsx3).

Speaks asynchronously and waits in short steps, so another thread (the hotkey) can
call `stop()` and Echo falls silent at once. Falls back to pyttsx3 if SAPI can't start.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
import wave
from collections.abc import Callable
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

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
        # Set by the orb: called with the loudness (0..1) of each 20 ms of speech.
        self.on_level: Callable[[float], None] | None = None
        # Set by echo cancellation: called with each chunk of audio as it is played.
        self.on_audio: Callable[[np.ndarray, int], None] | None = None
        self.output_stream: Callable[..., Any] | None = None   # sounddevice.OutputStream
        self._renderer: Any = None

    def speak(self, text: str) -> None:
        self._stop.clear()
        self.speaking = True
        try:
            if self.on_level is not None or self.on_audio is not None:
                try:
                    self._speak_with_level(text)
                    return
                except Exception:
                    log.exception("playing the voice ourselves failed; speaking the normal way")
                    self.on_level = self.on_audio = None
            self.voice.Speak(text, SVSF_ASYNC)
            while not self.voice.WaitUntilDone(100):   # 100 ms steps: stop() is noticed fast
                if self._stop.is_set():
                    self.voice.Speak("", SVSF_ASYNC | SVSF_PURGE)  # cut the current sentence
                    break
        finally:
            self.speaking = False

    def stop(self) -> None:
        self._stop.set()

    # -- speaking with loudness for the orb ------------------------------------------------
    def _render(self, text: str) -> tuple[int, np.ndarray]:
        """The same voice and speed, written to a WAV file instead of the speakers."""
        import win32com.client

        if self._renderer is None:
            self._renderer = win32com.client.Dispatch("SAPI.SpVoice")
        self._renderer.Voice = self.voice.Voice
        self._renderer.Rate = self.voice.Rate
        handle, path = tempfile.mkstemp(suffix=".wav", prefix="echo_voice_")
        os.close(handle)
        try:
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Open(path, 3)  # create for writing
            self._renderer.AudioOutputStream = stream
            self._renderer.Speak(text)
            stream.Close()
            with wave.open(path, "rb") as w:
                rate, channels = w.getframerate(), w.getnchannels()
                audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        finally:
            os.remove(path)
        return rate, audio.reshape(-1, channels)

    def _speak_with_level(self, text: str) -> None:
        from echo.ui.orb import loudness

        rate, audio = self._render(text)
        report = self.on_level or (lambda _level: None)
        if self.output_stream is None:
            import sounddevice

            self.output_stream = sounddevice.OutputStream
        play(audio, rate, report, self._stop, self.output_stream, loudness, self.on_audio)


def play(audio: np.ndarray, rate: int, report: Callable[[float], None],
         stop: threading.Event, output_stream: Callable[..., Any],
         loudness: Callable[[np.ndarray], float],
         on_chunk: Callable[[np.ndarray, int], None] | None = None) -> None:
    """Play int16 audio in 20 ms chunks, reporting each chunk's loudness. Ends early,
    within a chunk, when `stop` is set (the hotkey or "stop")."""
    import sounddevice

    position = 0

    def callback(out, frames, _time, _status) -> None:
        nonlocal position
        piece = audio[position:position + frames]
        out[:len(piece)] = piece
        out[len(piece):] = 0
        report(loudness(piece))
        if on_chunk is not None:
            on_chunk(piece, rate)   # echo cancellation: what is playing right now
        position += frames
        if position >= len(audio) or stop.is_set():
            raise sounddevice.CallbackStop

    try:
        with output_stream(samplerate=rate, channels=audio.shape[1], dtype="int16",
                           blocksize=max(1, rate // 50), callback=callback) as out:
            while out.active and not stop.is_set():
                time.sleep(0.03)
    finally:
        report(0.0)
