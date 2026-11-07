"""Filter Whisper hallucinations.

Whisper was trained on subtitled video, so on silence or noise it often "hears"
stock phrases. We drop a transcript when the model itself says the audio was
probably not speech AND the text looks like one of those phantoms.
"""

from __future__ import annotations

import re

PHANTOM_PHRASES = {
    "thank you", "thanks for watching", "thank you for watching", "you", "bye",
    "please subscribe", "subtitles by the amara org community", "thank you so much",
    "so", "okay", "uh", "um", "hmm",
}
NO_SPEECH_THRESHOLD = 0.6


def _simplify(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def is_phantom(text: str, no_speech_probs: list[float]) -> bool:
    simple = _simplify(text)
    if not simple:
        return True
    likely_silence = bool(no_speech_probs) and min(no_speech_probs) >= NO_SPEECH_THRESHOLD
    return likely_silence and simple in PHANTOM_PHRASES


def vocabulary_prompt(words: tuple[str, ...] | list[str]) -> str | None:
    """Whisper's `prompt` biases spelling toward these words. Phrased like a transcript."""
    words = [w.strip() for w in words if w.strip()]
    return ", ".join(words) + "." if words else None
