"""Speech-recognition hints from what Echo knows about you.

Whisper spells unusual names much better when they appear in its `prompt`. This
collects the fixed `[stt].vocabulary` words plus proper nouns found in saved facts
(people, places, brands) and rebuilds the prompt on every turn, so a fact you just
told Echo helps the very next time you say that name.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from echo.speech.stt.guard import vocabulary_prompt

_PROPER = re.compile(r"\b[A-Z][\w'’-]*[a-z][\w'’-]*(?:\s+[A-Z][\w'’-]*[a-z][\w'’-]*)*")
_COMMON_CAPITALISED = frozenset(
    "the a an i user echo he she they it we you my your his her their this that these those "
    "monday tuesday wednesday thursday friday saturday sunday january february march april "
    "may june july august september october november december today tomorrow yesterday "
    "mr mrs ms dr".split()
)


def proper_nouns(text: str) -> list[str]:
    """'The user's friend Arjun Venkataraman lives in Chennai.' -> [Arjun Venkataraman, Chennai]"""
    names = []
    for match in _PROPER.finditer(text):
        words = [w for w in re.sub(r"['’]s\b", "", match.group(0)).split()
                 if w.lower() not in _COMMON_CAPITALISED]
        if words:
            names.append(" ".join(words))
    return names


class VocabularyProvider:
    def __init__(self, static: Iterable[str], fact_texts: Callable[[], list[str]] | None = None,
                 max_words: int = 40) -> None:
        self.static = [w.strip() for w in static if w.strip()]
        self.fact_texts = fact_texts
        self.max_words = max_words

    def words(self) -> list[str]:
        found = list(self.static)
        if self.fact_texts is not None:
            try:
                for text in self.fact_texts():  # newest facts first
                    found.extend(proper_nouns(text))
            except Exception:  # hints are a nicety; never break listening
                pass
        unique, seen, count = [], set(), 0
        for w in found:
            key = w.lower()
            if key in seen:
                continue
            n = len(w.split())
            if count + n > self.max_words:
                break
            seen.add(key)
            unique.append(w)
            count += n
        return unique

    def prompt(self) -> str | None:
        return vocabulary_prompt(self.words())
