from __future__ import annotations

import io
import wave

import numpy as np

from echo.speech.audio import AudioClip


def clip_to_wav_bytes(clip: AudioClip) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(clip.sample_width)
        w.setframerate(clip.sample_rate)
        w.writeframes(clip.data)
    return buf.getvalue()


def clip_to_float32(clip: AudioClip, target_rate: int = 16000) -> np.ndarray:
    """int16 PCM -> float32 in [-1, 1] at `target_rate` (what Whisper expects)."""
    audio = np.frombuffer(clip.data, dtype=np.int16).astype(np.float32) / 32768.0
    if clip.sample_rate != target_rate and len(audio):
        old = np.arange(len(audio)) / clip.sample_rate
        new = np.arange(int(len(audio) * target_rate / clip.sample_rate)) / target_rate
        audio = np.interp(new, old, audio).astype(np.float32)
    return audio
