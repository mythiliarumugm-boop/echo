"""End-of-turn detection: did the user finish their sentence, or just pause?

Silence alone can't tell "What time is it? [stop]" from "Remind me to call Arjun
and... [thinking]". Measured on 2026-11-07: when speech stops mid-sentence,
Whisper (Groq and local) usually writes a trailing "..."; when it adds "." or "?"
anyway, the last word gives it away ("about.", "is?", "of"). Complete sentences
never ended that way in the test set.
"""

from __future__ import annotations

import re

# Words a finished sentence almost never ends on.
TRAILING_WORDS = frozenset(
    "and or but so because since although though while whereas if unless until than then "
    "of to for from with without about into onto at in on by as like "
    "the a an my your his her our their this that these those which who whose whom "
    "is are was were be been being am do does did can could would should will shall may might must "
    "um uh er erm hmm also plus versus vs".split()
)
_LAST_WORD = re.compile(r"([A-Za-z']+)\W*$")


def looks_unfinished(text: str) -> bool:
    text = text.strip()
    if not text:
        return False
    if text.endswith(("...", "…", ",", "-", "—", ":", ";")):
        return True
    match = _LAST_WORD.search(text)
    return bool(match) and match.group(1).lower() in TRAILING_WORDS
