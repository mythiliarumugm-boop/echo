"""Split sections into overlapping, roughly equal chunks (word-based; ~300 words ≈ 400 tokens)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from echo.knowledge.loaders import Section

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Chunk:
    text: str
    location: str


def _units(text: str, max_words: int) -> list[str]:
    """Paragraphs, falling back to sentences, then hard word windows for very long ones."""
    units: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = " ".join(para.split())
        if not para:
            continue
        if len(para.split()) <= max_words:
            units.append(para)
            continue
        for sentence in _SENTENCE_END.split(para):
            words = sentence.split()
            for i in range(0, len(words), max_words):
                units.append(" ".join(words[i: i + max_words]))
    return units


def chunk_sections(sections: list[Section], max_words: int = 300,
                   overlap_words: int = 45) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in sections:
        current: list[str] = []
        count = 0
        for unit in _units(section.text, max_words):
            n = len(unit.split())
            if current and count + n > max_words:
                chunks.append(Chunk(" ".join(current), section.location))
                tail = " ".join(current).split()[-overlap_words:] if overlap_words else []
                current, count = ([" ".join(tail)] if tail else []), len(tail)
            current.append(unit)
            count += n
        if current:
            text = " ".join(current).strip()
            if text and (not chunks or chunks[-1].text != text):
                chunks.append(Chunk(text, section.location))
    return chunks
