from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AudioClip:
    """Raw mono PCM audio, the hand-off format between the recorder and STT providers."""

    data: bytes
    sample_rate: int
    sample_width: int = 2  # bytes per sample (int16)
