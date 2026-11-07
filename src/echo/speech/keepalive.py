"""Keep the audio output device awake so the start of each reply isn't swallowed.

HDMI/DisplayPort sinks (TVs, monitors) and many Bluetooth headsets power down
their audio link after a moment of silence and need ~0.3-1 s to wake when a new
sound starts, so the first word of every reply gets cut. Holding one silent
output stream open on the default device keeps the link active. Windows mixes
it with the TTS voice, so it is inaudible and costs almost no CPU.
"""

from __future__ import annotations

import logging

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)


class AudioKeepAlive:
    def __init__(self, sample_rate: int = 48000) -> None:
        self.sample_rate = sample_rate
        self._stream: sd.OutputStream | None = None

    @staticmethod
    def _callback(outdata: np.ndarray, frames: int, time, status) -> None:  # noqa: ARG004
        outdata.fill(0)

    def start(self) -> None:
        if self._stream is not None:
            return
        try:
            self._stream = sd.OutputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                latency="high",  # large buffers = fewest wake-ups
                callback=self._callback,
            )
            self._stream.start()
        except Exception as exc:  # never stop Echo from talking because of this
            log.warning("audio keep-alive unavailable: %s", exc)
            self._stream = None

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    @property
    def active(self) -> bool:
        return self._stream is not None and self._stream.active
