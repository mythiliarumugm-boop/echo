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
from collections.abc import Callable

import numpy as np
import sounddevice as sd

from echo.config import AudioConfig
from echo.speech.audio import AudioClip
from echo.speech.vad import FRAME_SAMPLES, SAMPLE_RATE, SileroVAD, UtteranceDetector

log = logging.getLogger(__name__)

CHUNK_SECONDS = 0.1
DEAD_SECONDS = 3.0   # no audio at all for this long = the microphone needs reopening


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
        self._stream = self._open()
        self._silent_since: float | None = None
        self.on_frame: Callable[[np.ndarray], None] | None = None   # e.g. the orb's ripple
        # True after Echo spoke: its own voice is in the buffer and must be dropped. Audio
        # captured while Echo was only transcribing is kept, so the start of what you said
        # in that moment isn't lost.
        self.stale = True

    def _open(self):
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            device=resolve_input_device(self.config.input_device),
            callback=lambda data, frames, t, status: self._queue.put(data[:, 0].copy()),
        )
        stream.start()
        return stream

    def _get_frame(self) -> np.ndarray | None:
        """The next frame, or None after 0.5 s. A microphone that has sent nothing for
        DEAD_SECONDS (e.g. after the laptop slept) is opened again."""
        try:
            frame = self._queue.get(timeout=0.5)
            self._silent_since = None
            if self.on_frame is not None:
                try:
                    self.on_frame(frame)
                except Exception:   # a display hook must never stop listening
                    self.on_frame = None
            return frame
        except queue.Empty:
            now = time.monotonic()
            if self._silent_since is None:
                self._silent_since = now
            if now - self._silent_since >= DEAD_SECONDS:
                self._reopen()
            return None

    def _reopen(self) -> None:
        log.warning("the microphone stopped sending sound; opening it again")
        self._silent_since = None
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            pass
        try:
            self._stream = self._open()
        except Exception as exc:   # e.g. the device is gone: try again later
            log.warning("could not reopen the microphone: %s", exc)

    def mark_stale(self) -> None:
        self.stale = True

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
        if flush and self.stale:  # Echo spoke since: drop its own voice from the buffer
            self._flush()
            self.vad.reset()
            self.stale = False
        if flush and announce:
            print("(listening...)")
        deadline = time.monotonic() + (cfg.max_wait if max_wait is None else max_wait)
        while True:
            frame = self._get_frame()
            if frame is not None and len(frame) == FRAME_SAMPLES:
                if detector.push(frame, self.vad(frame)):
                    return AudioClip(detector.audio().tobytes(), SAMPLE_RATE)
            if not detector.started and time.monotonic() > deadline:
                return None

    def window(self, seconds: float, flush: bool = False,
               process: Callable[[np.ndarray], np.ndarray] | None = None) -> AudioClip | None:
        """The next `seconds` of raw audio, speech or not (for hearing "stop" while Echo
        talks: its voice never pauses long enough for an utterance to end)."""
        if flush:
            self._flush()
        frames: list[np.ndarray] = []
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            frame = self._get_frame()
            if frame is not None:
                frames.append(process(frame) if process is not None else frame)
        if not frames:
            return None
        return AudioClip(np.concatenate(frames).tobytes(), SAMPLE_RATE)

    def close(self) -> None:
        self._stream.stop()
        self._stream.close()


class EnergyRecorder:
    """v0.2 recorder: loudness threshold, recalibrated each turn. Fallback only."""

    def __init__(self, config: AudioConfig) -> None:
        self.config = config

    def mark_stale(self) -> None:
        """Nothing to drop: this recorder opens the microphone fresh each time."""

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
