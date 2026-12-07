"""Wake word: only answer speech addressed to Echo ("Echo, what time is it?")."""

from __future__ import annotations

import re

# What Whisper writes when people say "Echo" at the start of a sentence.
DEFAULT_WAKE_WORDS = ("hey echo", "hi echo", "ok echo", "okay echo", "echo", "eko", "ekko",
                      "ecko", "eco")


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s']", " ", text.lower()).split())


def strip_wake_word(text: str, wake_words=DEFAULT_WAKE_WORDS) -> tuple[bool, str]:
    """(addressed to Echo?, the request without the wake word).

    Only the START of the sentence counts: "turn the echo off" is not a wake word.
    """
    words = text.strip().split()
    normalized = _norm(text).split()
    for wake in sorted(wake_words, key=lambda w: -len(w.split())):  # "hey echo" before "echo"
        wake_parts = wake.split()
        if normalized[: len(wake_parts)] == wake_parts:
            rest = " ".join(words[len(wake_parts):]).lstrip(" ,.!?-:")
            return True, rest
    return False, text.strip()
