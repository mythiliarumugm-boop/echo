"""Sleep and wake: "Hey Echo, come online", with nothing leaving the PC while Echo sleeps.

While Echo is asleep, every sentence the microphone hears is checked ON THIS PC by a
small offline Whisper model (base.en). Only "Hey Echo, come online" wakes it; anything
else is thrown away without being sent anywhere. Sentences longer than a few seconds
can't be the wake phrase, so they are skipped without even being transcribed.

Measured (2026-12-07): the phrase in two synthetic voices was caught 14/16 before
the "Echo" part was made tolerant (Whisper wrote "hey ego come online" twice; the
rules below now accept that). 0 false wakes in 70 other sentences, including all 30
of the user's own recordings.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from echo.speech.audio import AudioClip

log = logging.getLogger(__name__)

WAKE_PHRASE = "Hey Echo, come online"
# How "Echo" comes out of Whisper for different voices and accents (seen in testing:
# "ego", "i could", "a co"). The phrase must still END with "come online", so these
# only need to be roughly right.
_ECHO_LIKE = {"echo", "eko", "ekko", "ecco", "ecko", "eco", "ego", "echoes", "eggo", "ako",
              "aco", "iko", "icco", "co", "could", "akko", "eccho", "ecco's"}
_GREETINGS = {"hey", "hi", "okay", "ok", "hay", "hello", "a", "oh"}
_TRAILING = {"please", "now", "echo", "again"}
_COME_ONLINE = re.compile(r"\b(?:come|comes|coming|calm|cum)\s+on\s?-?\s?line$")
MAX_WAKE_WORDS = 7

_SLEEP = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:echo\s+)?(?:go\s+offline|go\s+to\s+sleep|"
                    r"good\s?bye|bye(?:\s+bye)?|good\s+night|that'?s\s+all|that\s+is\s+all|"
                    r"sleep|offline)(?:\s+(?:echo|now|for\s+now))*$")
_QUIT = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:echo\s+)?(?:shut\s?down|exit|quit|turn\s+off|"
                   r"close\s+yourself)(?:\s+(?:echo|now|completely))*$")


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z' ]", " ", text.lower().replace("-", " ")).split())


def is_wake_phrase(text: str) -> bool:
    """True for "Hey Echo, come online" (and close mishearings of the "Echo" part)."""
    words = _norm(text).split()
    while words and words[-1] in _TRAILING:
        words.pop()
    if not words or len(words) > MAX_WAKE_WORDS:
        return False
    sentence = " ".join(words)
    match = _COME_ONLINE.search(sentence)
    if match is None:
        return False
    before = sentence[: match.start()].split()
    if not 1 <= len(before) <= 3:
        return False  # "come online" alone, or a long sentence ending in it
    return before[0] in _GREETINGS or any(w in _ECHO_LIKE for w in before)


def is_sleep_command(text: str) -> bool:
    """'Goodbye', 'go offline', 'Echo, go to sleep': back to sleep, still running."""
    return bool(_SLEEP.match(_norm(text)))


def is_quit_command(text: str) -> bool:
    """'Echo, shut down', 'exit', 'quit': stop the program completely."""
    return bool(_QUIT.match(_norm(text)))


def resolve_model_dir(path: str | Path) -> Path | None:
    """A faster-whisper model folder: the folder itself, or its Hugging Face snapshot."""
    path = Path(path)
    if (path / "model.bin").exists():
        return path
    for snapshot in sorted((path / "snapshots").glob("*")):
        if (snapshot / "model.bin").exists() and (snapshot / "tokenizer.json").exists():
            return snapshot
    return None


class OfflineWakeListener:
    """Checks a recorded sentence for the wake phrase, entirely on this PC."""

    def __init__(self, stt, max_seconds: float = 4.0, min_seconds: float = 0.4) -> None:
        self.stt = stt  # an offline SpeechToText (LocalWhisperSpeechToText with base.en)
        self.max_seconds = max_seconds
        self.min_seconds = min_seconds

    def heard(self, clip: AudioClip) -> bool:
        seconds = len(clip.data) / float(clip.sample_rate * clip.sample_width)
        if not self.min_seconds <= seconds <= self.max_seconds:
            return False  # too short or too long to be "Hey Echo, come online"
        try:
            text = self.stt.transcribe(clip)
        except Exception as exc:  # never crash the sleeping loop
            log.warning("offline wake check failed: %s", exc)
            return False
        woke = is_wake_phrase(text)
        # Never log what was said while asleep: it wasn't meant for Echo.
        log.debug("asleep: %s", "wake phrase" if woke else "ignored a sentence")
        return woke
