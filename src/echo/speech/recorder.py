"""Microphone capture with simple energy-based voice activity detection.

Roadmap: replace the energy threshold with a proper VAD (e.g. Silero) and add a
wake-word stage in front of it ("Hey Echo").
"""

from __future__ import annotations

import numpy as np
import sounddevice as sd

from echo.config import AudioConfig
from echo.speech.audio import AudioClip

CHUNK_SECONDS = 0.1


class MicrophoneRecorder:
    def __init__(self, config: AudioConfig) -> None:
        self.config = config

    def record(self) -> AudioClip | None:
        """Record one utterance. Returns None if nobody spoke within `max_wait` seconds."""
        cfg = self.config
        chunk_size = int(cfg.sample_rate * CHUNK_SECONDS)
        chunks: list[np.ndarray] = []
        started = False
        quiet_time = 0.0
        waited = 0.0

        with sd.InputStream(samplerate=cfg.sample_rate, channels=1, dtype="int16") as stream:
            # Sample the room for half a second to learn how loud "silence" is.
            background = [np.abs(stream.read(chunk_size)[0]).mean() for _ in range(5)]
            threshold = max(float(np.mean(background)) * 2.5, 300.0)

            print("(listening...)")
            while True:
                data, _ = stream.read(chunk_size)
                loud = np.abs(data).mean() > threshold

                if loud:
                    started = True
                    quiet_time = 0.0
                elif started:
                    quiet_time += CHUNK_SECONDS
                else:
                    waited += CHUNK_SECONDS
                    if waited >= cfg.max_wait:
                        return None

                if started:
                    chunks.append(data.copy())
                    too_long = len(chunks) * CHUNK_SECONDS >= cfg.max_length
                    if quiet_time >= cfg.silence_after or too_long:
                        break

        return AudioClip(np.concatenate(chunks).tobytes(), cfg.sample_rate)
