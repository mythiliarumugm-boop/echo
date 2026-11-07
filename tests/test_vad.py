from __future__ import annotations

import numpy as np

from echo.speech.vad import FRAME_SAMPLES, FRAME_SECONDS, UtteranceDetector


def frames(n: int, value: int) -> list[np.ndarray]:
    return [np.full(FRAME_SAMPLES, value, dtype=np.int16) for _ in range(n)]


def feed(det: UtteranceDetector, probs: list[float], values: list[int] | None = None):
    """Push frames; return index of the frame that completed the utterance, or None."""
    values = values or list(range(len(probs)))
    for i, (p, v) in enumerate(zip(probs, values, strict=True)):
        if det.push(np.full(FRAME_SAMPLES, v, dtype=np.int16), p):
            return i
    return None


def secs(s: float) -> int:
    return round(s / FRAME_SECONDS)


def test_pre_roll_keeps_audio_before_trigger():
    det = UtteranceDetector(pre_roll=0.3, silence_after=0.3, min_speech=0.1)
    silence, speech, tail = secs(1.0), secs(1.0), secs(0.3)
    probs = [0.0] * silence + [0.9] * speech + [0.0] * tail
    assert feed(det, probs) is not None
    audio = det.audio()
    first_frame_value = int(audio[0])
    # The clip starts ~0.3 s (pre-roll) before the first speech frame, not at the trigger.
    assert silence - first_frame_value == secs(0.3)


def test_short_click_is_ignored_and_listening_continues():
    det = UtteranceDetector(silence_after=0.2, min_speech=0.25)
    probs = [0.9] * 4 + [0.0] * secs(0.3)          # ~0.13 s burst
    assert feed(det, probs) is None and not det.started  # discarded, still waiting
    assert feed(det, [0.9] * secs(0.5) + [0.0] * secs(0.3)) is not None


def test_isolated_spikes_do_not_trigger():
    det = UtteranceDetector(start_frames=3)
    assert feed(det, [0.9, 0.1, 0.9, 0.1, 0.9, 0.1] * 10) is None
    assert not det.started


def test_ends_after_silence_but_not_at_short_pause():
    det = UtteranceDetector(silence_after=0.7, min_speech=0.1)
    pause = [0.0] * secs(0.4)  # a mid-sentence pause shorter than silence_after
    probs = [0.9] * secs(0.5) + pause + [0.9] * secs(0.5) + [0.0] * secs(0.8)
    done = feed(det, probs)
    assert done is not None and done > secs(1.4)  # completed only after the final silence


def test_max_length_cuts_off():
    det = UtteranceDetector(max_length=1.0, min_speech=0.1)
    assert feed(det, [0.9] * secs(3.0)) is not None
    assert len(det.audio()) <= (secs(1.0) + 1) * FRAME_SAMPLES


def test_trailing_silence_trimmed():
    det = UtteranceDetector(pre_roll=0.0, silence_after=1.0, min_speech=0.1)
    feed(det, [0.9] * secs(0.5) + [0.0] * secs(1.0))
    seconds = len(det.audio()) / 16000
    assert seconds < 0.5 + 0.3  # ~150 ms of tail kept, not the full 1 s
