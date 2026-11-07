"""Voice activity detection.

`SileroVAD` runs the Silero v5 ONNX model through onnxruntime (no PyTorch).
`UtteranceDetector` is the pure state machine that turns per-frame speech
probabilities into one utterance: it keeps a pre-roll so the first word isn't
clipped, waits for a short run of speech before triggering (ignores clicks),
and ends after a stretch of silence.
"""

from __future__ import annotations

import logging
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # Silero v5 frame size at 16 kHz = 32 ms
FRAME_SECONDS = FRAME_SAMPLES / SAMPLE_RATE
SILERO_URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"


def ensure_silero_model(path: Path) -> Path:
    """Return the model path, downloading the ~2 MB file from the official repo if missing."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        log.info("downloading Silero VAD model to %s", path)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(SILERO_URL, tmp)
        tmp.replace(path)
    return path


class SileroVAD:
    CONTEXT = 64  # v5 expects the last 64 samples of the previous frame prepended

    def __init__(self, model_path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(model_path), opts, providers=["CPUExecutionProvider"]
        )
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, self.CONTEXT), dtype=np.float32)

    def __call__(self, frame_int16: np.ndarray) -> float:
        """Speech probability (0..1) for one 512-sample int16 frame."""
        frame = frame_int16.astype(np.float32).reshape(1, -1) / 32768.0
        x = np.concatenate([self._context, frame], axis=1)
        out, self._state = self._session.run(
            None, {"input": x, "state": self._state, "sr": np.array(SAMPLE_RATE, dtype=np.int64)}
        )
        self._context = x[:, -self.CONTEXT:]
        return float(out[0][0])


@dataclass
class UtteranceDetector:
    """Feed (frame, speech_prob) pairs; `push` returns True when the utterance is complete."""

    threshold: float = 0.5
    pre_roll: float = 0.3        # seconds kept from before speech was detected
    start_frames: int = 3        # consecutive speech frames needed to trigger (~96 ms)
    silence_after: float = 0.7   # seconds of silence that end the utterance
    min_speech: float = 0.25     # shorter bursts are treated as noise and discarded
    max_length: float = 15.0

    _pre: deque = field(init=False)
    _frames: list = field(init=False, default_factory=list)
    _run: int = field(init=False, default=0)
    _voiced: int = field(init=False, default=0)
    _silent: int = field(init=False, default=0)
    started: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        self._pre = deque(maxlen=max(1, round(self.pre_roll / FRAME_SECONDS)) + self.start_frames)

    @property
    def end_silence_frames(self) -> int:
        return max(1, round(self.silence_after / FRAME_SECONDS))

    def reset(self) -> None:
        self._pre.clear()
        self._frames = []
        self._run = self._voiced = self._silent = 0
        self.started = False

    def push(self, frame: np.ndarray, prob: float) -> bool:
        speech = prob >= self.threshold
        if not self.started:
            self._pre.append(frame)
            self._run = self._run + 1 if speech else 0
            if self._run >= self.start_frames:
                self.started = True
                self._frames = list(self._pre)  # includes pre-roll + the trigger frames
                self._voiced = self._run
            return False

        self._frames.append(frame)
        if speech:
            self._voiced += 1
            self._silent = 0
        else:
            self._silent += 1

        if len(self._frames) * FRAME_SECONDS >= self.max_length:
            return True
        if self._silent >= self.end_silence_frames:
            if self._voiced * FRAME_SECONDS < self.min_speech:
                self.reset()  # just a click or a cough - keep waiting
                return False
            return True
        return False

    def audio(self) -> np.ndarray:
        """The utterance with trailing silence trimmed to ~150 ms."""
        keep = len(self._frames) - max(0, self._silent - round(0.15 / FRAME_SECONDS))
        return np.concatenate(self._frames[:keep]) if self._frames else np.zeros(0, np.int16)
