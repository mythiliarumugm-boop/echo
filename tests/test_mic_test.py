from __future__ import annotations

import numpy as np
import pytest

from echo.speech.mic_test import analyse, bar

SR = 16000


def signal(voice_peak: float, noise: float = 0.002, seconds: float = 3.0) -> np.ndarray:
    """1 s room noise, 1.5 s 'voice' (220 Hz tone) at the given peak, then noise."""
    rng = np.random.default_rng(0)
    n = int(SR * seconds)
    x = rng.normal(0, noise, n)
    t = np.arange(int(SR * 1.5)) / SR
    x[SR: SR + len(t)] += voice_peak * np.sin(2 * np.pi * 220 * t)
    return (np.clip(x, -1, 1) * 32767).astype(np.int16)


@pytest.mark.parametrize(
    ("peak", "verdict"),
    [(0.01, "silent"), (0.07, "too quiet"), (0.20, "quiet"), (0.5, "good"), (1.2, "too loud")],
)
def test_verdicts(peak, verdict):
    assert analyse(signal(peak)).verdict == verdict


def test_user_measured_levels_are_flagged():
    # 2026-11-07: the user's clips peaked at 1-17 %; the ones at 1-7 % lost "Echo".
    assert analyse(signal(0.06)).verdict in ("too quiet", "silent")
    assert "80-100" in analyse(signal(0.07)).advice


def test_noise_only_is_silent():
    assert analyse(signal(0.0, noise=0.01)).verdict == "silent"


def test_bar():
    assert bar(50, 10) == "#####....." and bar(0, 4) == "...." and bar(150, 4) == "####"
