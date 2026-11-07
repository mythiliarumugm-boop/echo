"""Skill definition and registry.

A skill is a plain Python function plus metadata:
  * a JSON-schema description of its parameters, so an LLM can call it as a tool;
  * a risk level, so the safety policy can decide whether it may run unattended.

Risk levels are the foundation for the future autonomous agent: the agent will
call the very same skills, and the same policy will gate them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Risk(StrEnum):
    SAFE = "safe"          # read-only or trivially reversible (tell the time, open a website)
    CONFIRM = "confirm"    # has side effects; ask the user first (send email, delete file)
    BLOCKED = "blocked"    # never allowed to run automatically


def _empty_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}}


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    handler: Callable[..., str]
    parameters: dict[str, Any] = field(default_factory=_empty_schema)
    risk: Risk = Risk.SAFE
    # For CONFIRM skills: builds the exact yes/no question from the call's arguments,
    # e.g. "Should I forget that your wifi password is in the blue notebook?"
    confirm_question: Callable[[dict[str, Any]], str] | None = None

    def run(self, **kwargs: Any) -> str:
        return self.handler(**kwargs)


class SkillRegistry:
    """Holds every skill Echo knows about, looked up by name."""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> Skill:
        if skill.name in self._skills:
            raise ValueError(f"Skill '{skill.name}' is already registered")
        self._skills[skill.name] = skill
        return skill

    def skill(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any] | None = None,
        risk: Risk = Risk.SAFE,
    ) -> Callable[[Callable[..., str]], Callable[..., str]]:
        """Decorator form of `register`."""

        def decorator(func: Callable[..., str]) -> Callable[..., str]:
            self.register(Skill(name, description, func, parameters or _empty_schema(), risk))
            return func

        return decorator

    def get(self, name: str) -> Skill | None:
        return self._skills.get(name)

    def all(self) -> list[Skill]:
        return list(self._skills.values())

    def __contains__(self, name: object) -> bool:
        return name in self._skills

    def __iter__(self) -> Iterator[Skill]:
        return iter(self._skills.values())

    def __len__(self) -> int:
        return len(self._skills)
