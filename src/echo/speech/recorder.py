"""Microphone capture.

`SileroRecorder` (default) keeps one input stream open for the whole session, so
no audio is lost to opening the mic each turn, and uses Silero VAD + pre-roll to
find the utterance. `EnergyRecorder` is the original loudness-threshold recorder,
kept as a fallback when the VAD model is unavailable.
"""

from __future__ import annotations

import logging
import queue
import time

import numpy as np
import sounddevice as sd

from echo.config import AudioConfig
from echo.speech.audio import AudioClip
from echo.speech.vad import FRAME_SAMPLES, SAMPLE_RATE, SileroVAD, UtteranceDetector

log = logging.getLogger(__name__)

CHUNK_SECONDS = 0.1


def resolve_input_device(spec: str) -> int | None:
    """'' = system default; a number = device index; else the first input whose name matches."""
    spec = spec.strip()
    if not spec:
        return None
    if spec.isdigit():
        return int(spec)
    for index, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0 and spec.lower() in dev["name"].lower():
            return index
    log.warning("input device %r not found; using the default microphone", spec)
    return None


def list_input_devices() -> list[str]:
    default = sd.default.device[0]
    return [
        f"{'*' if i == default else ' '} {i:2d}  {d['name']}"
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


class SileroRecorder:
    def __init__(self, config: AudioConfig, vad: SileroVAD) -> None:
        self.config = config
        self.vad = vad
        self._queue: queue.Queue[np.ndarray] = queue.Queue()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            device=resolve_input_device(config.input_device),
            callback=lambda data, frames, t, status: self._queue.put(data[:, 0].copy()),
        )
        self._stream.start()

    def _flush(self) -> None:
        """Drop audio captured while Echo was talking or thinking (it would hear itself)."""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def record(self, max_wait: float | None = None, flush: bool = True,
               announce: bool = True) -> AudioClip | None:
        cfg = self.config
        detector = UtteranceDetector(
            threshold=cfg.vad_threshold,
            pre_roll=cfg.pre_roll,
            silence_after=cfg.silence_after,
            min_speech=cfg.min_speech,
            max_length=cfg.max_length,
        )
        if flush:  # new turn: drop audio of Echo's own voice. Continuations keep everything.
            self._flush()
            self.vad.reset()
            if announce:
                print("(listening...)")
        deadline = time.monotonic() + (cfg.max_wait if max_wait is None else max_wait)
        while True:
            try:
                frame = self._queue.get(timeout=0.5)
            except queue.Empty:
                frame = None
            if frame is not None and len(frame) == FRAME_SAMPLES:
                if detector.push(frame, self.vad(frame)):
                    return AudioClip(detector.audio().tobytes(), SAMPLE_RATE)
            if not detector.started and time.monotonic() > deadline:
                return None

    def close(self) -> None:
        self._stream.stop()
        self._stream.close()


class EnergyRecorder:
    """v0.2 recorder: loudness threshold, recalibrated each turn. Fallback only."""

    def __init__(self, config: AudioConfig) -> None:
        self.config = config

    def record(self, max_wait: float | None = None, flush: bool = True,
               announce: bool = True) -> AudioClip | None:
        cfg = self.config
        chunk_size = int(cfg.sample_rate * CHUNK_SECONDS)
        chunks: list[np.ndarray] = []
        started = False
        quiet_time = 0.0
        waited = 0.0

        device = resolve_input_device(cfg.input_device)
        with sd.InputStream(samplerate=cfg.sample_rate, channels=1, dtype="int16",
                            device=device) as stream:
            background = [np.abs(stream.read(chunk_size)[0]).mean() for _ in range(5)]
            threshold = max(float(np.mean(background)) * 2.5, 300.0)

            if announce:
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
                    if waited >= (cfg.max_wait if max_wait is None else max_wait):
                        return None

                if started:
                    chunks.append(data.copy())
                    too_long = len(chunks) * CHUNK_SECONDS >= cfg.max_length
                    if quiet_time >= cfg.silence_after or too_long:
                        break

        return AudioClip(np.concatenate(chunks).tobytes(), cfg.sample_rate)


# Backwards-compatible name used by older code and docs.
MicrophoneRecorder = EnergyRecorder
