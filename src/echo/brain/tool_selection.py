"""Offer the language model only the tools that fit the request.

With ~35 skills, their descriptions alone were ~2,800 tokens per request - on Groq's
free tier (8,000 tokens/minute) that allowed only one question every ~40 s. Each tool's
description is embedded once (the local model Echo already uses for documents); a
request gets the closest `top_k` tools by meaning, plus a few always-on ones, plus
the tools used in the previous turn (so "delete them" after "find my drafts" works).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import numpy as np

from echo.skills.base import Skill

ALWAYS = ("get_time", "get_date", "search_knowledge", "remember_fact", "open_app",
          "do_task_on_screen")


class ToolSelector:
    def __init__(self, embed_query: Callable[[str], np.ndarray],
                 embed_documents: Callable[[list[str]], np.ndarray],
                 top_k: int = 10, always: Iterable[str] = ALWAYS) -> None:
        self.embed_query = embed_query
        self.embed_documents = embed_documents
        self.top_k = top_k
        self.always = set(always)
        self._cache: dict[str, np.ndarray] = {}

    @staticmethod
    def _text(skill: Skill) -> str:
        return f"{skill.name.replace('_', ' ')}: {skill.description}"

    def _vectors(self, skills: list[Skill]) -> np.ndarray:
        missing = [s for s in skills if self._text(s) not in self._cache]
        if missing:
            for s, v in zip(missing, self.embed_documents([self._text(s) for s in missing]),
                            strict=True):
                self._cache[self._text(s)] = np.asarray(v, dtype=np.float32)
        return np.stack([self._cache[self._text(s)] for s in skills])

    def select(self, query: str, skills: list[Skill], recent: Iterable[str] = ()) -> list[Skill]:
        if len(skills) <= self.top_k + len(self.always):
            return skills
        keep = self.always | set(recent)
        scores = self._vectors(skills) @ np.asarray(self.embed_query(query), dtype=np.float32)
        ranked = [skills[i] for i in np.argsort(-scores)]
        chosen = {s.name for s in ranked[: self.top_k]}
        return [s for s in skills if s.name in chosen or s.name in keep]
