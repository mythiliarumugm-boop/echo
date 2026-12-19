"""Cutting Echo off mid-sentence by voice: "stop", "Echo, stop", "Echo, wait".

While Echo talks, its own voice comes back through the microphone without a pause, so a
normal "wait for the end of the sentence" recording never ends. Instead the listener takes
the raw audio in short overlapping slices, transcribes them with the offline Whisper model
(nothing is sent online) and drops the words Echo is saying right now. If what's left
contains a stop word or "Echo", Echo stops talking.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable

from echo.speech.audio import AudioClip

log = logging.getLogger(__name__)

SLICE_SECONDS = 2.0     # new audio per check
OVERLAP_SECONDS = 1.0   # kept from the previous slice, so "Echo, st|op" isn't split
TRIGGERS = {"stop", "wait", "enough", "cancel", "pause", "quiet", "echo", "hold"}
_WORDS = re.compile(r"[a-z']+")


def wants_to_interrupt(heard: str, speaking: str) -> bool:
    """True if the user said a stop word (or "Echo") that isn't one of Echo's own words."""
    own = set(_WORDS.findall(speaking.lower()))
    new = {w.strip("'") for w in _WORDS.findall(heard.lower())} - own
    return bool(new & TRIGGERS)


def _tail(clip: AudioClip, seconds: float) -> AudioClip:
    keep = int(clip.sample_rate * seconds) * clip.sample_width
    return AudioClip(clip.data[-keep:], clip.sample_rate, clip.sample_width)


def _join(a: AudioClip | None, b: AudioClip) -> AudioClip:
    return b if a is None else AudioClip(a.data + b.data, b.sample_rate, b.sample_width)


class Interrupter:
    """Wraps `say`: listens while Echo speaks and calls `stop_speaking` on a stop."""

    def __init__(self, recorder, stt, stop_speaking: Callable[[], None],
                 slice_seconds: float = SLICE_SECONDS, canceller=None) -> None:
        self.recorder = recorder   # needs window(seconds, flush, process)
        self.stt = stt
        self.canceller = canceller   # EchoCanceller: takes Echo's voice out of the mic
        self.stop_speaking = stop_speaking
        self.slice_seconds = slice_seconds
        self.interrupted = False

    def _listen(self, speaking: str, done: threading.Event) -> None:
        previous: AudioClip | None = None
        first = True
        while not done.is_set():
            try:
                if self.canceller is not None:
                    clip = self.recorder.window(self.slice_seconds, flush=first,
                                                process=self.canceller.clean)
                else:
                    clip = self.recorder.window(self.slice_seconds, flush=first)
                first = False
                if clip is None or done.is_set():
                    continue
                heard = self.stt.transcribe(_join(previous, clip))
                previous = _tail(clip, OVERLAP_SECONDS)
                if wants_to_interrupt(heard, speaking):
                    log.info("interrupted by voice: %r", heard)
                    self.interrupted = True
                    self.stop_speaking()
                    return
            except Exception:   # listening must never break speaking
                log.exception("interrupt listener failed")
                return

    def wrap(self, say: Callable[[str], None]) -> Callable[[str], None]:
        def say_and_listen(text: str) -> None:
            self.interrupted = False
            if self.canceller is not None:
                self.canceller.start()
            done = threading.Event()
            listener = threading.Thread(target=self._listen, args=(text, done),
                                        name="echo-interrupt", daemon=True)
            listener.start()
            try:
                say(text)
            finally:
                done.set()
                # One reader at a time: wait for the listener to finish its slice.
                listener.join(self.slice_seconds + 10)
        return say_and_listen
