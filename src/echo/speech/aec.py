"""Echo cancellation: remove Echo's own voice from the microphone while it talks.

Laptop speakers sit next to the microphone, so while Echo talks the mic hears Echo louder
than you, and speech recognition only follows the loudest voice. WebRTC's echo canceller
(the one video calls use, via the optional `aec` extra) subtracts what Echo is playing,
so "Echo, stop" can be heard over it. Needs: pip install -e .[aec]
"""

from __future__ import annotations

import logging
import threading

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000
FRAME = RATE // 100          # the canceller works in 10 ms frames
MAX_REFERENCE = RATE * 3     # never keep more than 3 s of unplayed reference


def available() -> bool:
    try:
        from livekit import rtc  # noqa: F401
    except Exception:
        return False
    return True


class EchoCanceller:
    def __init__(self) -> None:
        from livekit import rtc

        self._rtc = rtc
        self._apm = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=True,
                                              high_pass_filter=True)
        self._reference = np.zeros(0, dtype=np.int16)
        self._pending = np.zeros(0, dtype=np.int16)   # mic samples short of a full frame
        self._lock = threading.Lock()

    def start(self) -> None:
        """A new sentence: forget leftover reference audio."""
        with self._lock:
            self._reference = np.zeros(0, dtype=np.int16)
            self._pending = np.zeros(0, dtype=np.int16)

    def played(self, piece: np.ndarray, rate: int) -> None:
        """Called from the audio thread with each chunk just sent to the speakers."""
        mono = piece[:, 0] if piece.ndim > 1 else piece
        if len(mono) == 0:
            return
        if rate != RATE:
            n = max(1, round(len(mono) * RATE / rate))
            mono = np.interp(np.linspace(0, len(mono) - 1, n), np.arange(len(mono)),
                             mono.astype(np.float32)).astype(np.int16)
        with self._lock:
            self._reference = np.concatenate([self._reference, mono])[-MAX_REFERENCE:]

    def _frame(self, samples: np.ndarray):
        return self._rtc.AudioFrame(samples.astype(np.int16).tobytes(), RATE, 1, FRAME)

    def clean(self, mic: np.ndarray) -> np.ndarray:
        """Microphone samples (16 kHz) with Echo's voice taken out. Call it as the audio
        arrives, so each piece is paired with what was playing at that moment."""
        with self._lock:
            data = np.concatenate([self._pending, mic.astype(np.int16)])
            out: list[np.ndarray] = []
            usable = len(data) - len(data) % FRAME
            for i in range(0, usable, FRAME):
                if len(self._reference) >= FRAME:
                    ref, self._reference = self._reference[:FRAME], self._reference[FRAME:]
                else:   # nothing playing (yet, or any more)
                    ref = np.zeros(FRAME, dtype=np.int16)
                self._apm.process_reverse_stream(self._frame(ref))
                frame = self._frame(data[i:i + FRAME])
                self._apm.process_stream(frame)
                out.append(np.frombuffer(bytes(frame.data), dtype=np.int16).copy())
            self._pending = data[usable:]
        return np.concatenate(out) if out else np.zeros(0, dtype=np.int16)
