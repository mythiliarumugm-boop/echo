"""Cutting Echo off mid-sentence by voice: "stop", "Echo, stop", "Echo, wait".

While Echo talks, a listener checks short bits of speech with the offline Whisper model
(nothing is sent online). Echo's own voice comes back through the microphone, so a piece
is ignored when its words are ones Echo is saying right now.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable

from echo.agent.control import is_stop_command

log = logging.getLogger(__name__)

MAX_CLIP_SECONDS = 4.0      # "Echo, stop" is short; longer pieces are Echo's own voice
_ECHO_FIRST = re.compile(r"^\W*(?:hey\s+)?echo\b")
_WORDS = re.compile(r"[a-z']+")


def wants_to_interrupt(heard: str, speaking: str) -> bool:
    """A short stop ("stop", "okay stop", "Echo, wait") that isn't Echo hearing itself."""
    words = _WORDS.findall(heard.lower())
    if not words or len(words) > 5:
        return False
    own = set(_WORDS.findall(speaking.lower()))
    if all(w in own for w in words):
        return False   # Echo's own words coming back through the speakers
    text = " ".join(words)
    return is_stop_command(text) or bool(_ECHO_FIRST.match(text))


class Interrupter:
    """Wraps `say`: listens while Echo speaks and calls `stop_speaking` on a stop."""

    def __init__(self, recorder, stt, stop_speaking: Callable[[], None],
                 listen_seconds: float = 0.5) -> None:
        self.recorder = recorder
        self.stt = stt
        self.stop_speaking = stop_speaking
        self.listen_seconds = listen_seconds
        self.interrupted = False

    def _listen(self, speaking: str, done: threading.Event) -> None:
        first = True
        while not done.is_set():
            try:
                clip = self.recorder.record(max_wait=self.listen_seconds, flush=first,
                                            announce=False)
                first = False
                if clip is None or done.is_set():
                    continue
                seconds = len(clip.data) / float(clip.sample_rate * clip.sample_width)
                if seconds > MAX_CLIP_SECONDS:
                    continue
                heard = self.stt.transcribe(clip)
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
            done = threading.Event()
            listener = threading.Thread(target=self._listen, args=(text, done),
                                        name="echo-interrupt", daemon=True)
            listener.start()
            try:
                say(text)
            finally:
                done.set()
                # The recorder has one reader at a time: wait until the listener lets go
                # (at most the end of the piece it is hearing).
                listener.join(20)
        return say_and_listen
