"""Permission policy: decides whether a skill may run.

Today this only gates voice-command skills. In the agent phase it becomes the
single choke point every autonomous action passes through, so tightening the
policy (allow-lists, rate limits, "never touch banking sites", etc.) happens
here, not scattered across skills.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from echo.skills.base import Risk, Skill

Confirmer = Callable[[str], bool]


class PermissionPolicy:
    def __init__(self, confirm: Confirmer | None = None) -> None:
        """`confirm` asks the user a yes/no question; None means CONFIRM skills are refused."""
        self._confirm = confirm

    def allows(self, skill: Skill, args: dict[str, Any]) -> bool:
        risk, _ = skill.assess(args)
        if risk is Risk.BLOCKED:
            return False
        if risk is Risk.CONFIRM:
            if self._confirm is None:
                return False
            return bool(self._confirm(self.describe(skill, args)))
        return True

    @staticmethod
    def describe(skill: Skill, args: dict[str, Any]) -> str:
        if skill.confirm_question is not None:
            try:
                return skill.confirm_question(args)
            except Exception:  # still ask, briefly, rather than skip the check
                detail = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in args.items())
                return f"Should I {skill.name.replace('_', ' ')} ({detail})?"
        detail = ", ".join(f"{k} {v}" for k, v in args.items())
        action = skill.description.rstrip(".")
        return f"Should I {action[0].lower()}{action[1:]}{f' ({detail})' if detail else ''}?"
