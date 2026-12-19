"""Runs skills by name, enforcing the permission policy and writing an audit log.

Everything that *does* something on the user's machine goes through here.
"""

from __future__ import annotations

import logging
from typing import Any

from echo.core.safety import PermissionPolicy
from echo.skills.base import Risk, SkillRegistry

audit_log = logging.getLogger("echo.audit")


class ToolExecutor:
    def __init__(self, registry: SkillRegistry, policy: PermissionPolicy) -> None:
        self.registry = registry
        self.policy = policy

    def execute(self, name: str, args: dict[str, Any] | None = None) -> str:
        """Run a skill and return a short text result (never raises for skill failures)."""
        args = args or {}
        skill = self.registry.get(name)
        if skill is None:
            audit_log.warning("unknown skill requested: %s %s", name, args)
            return f"Error: there is no skill called {name}."
        known = (skill.parameters or {}).get("properties")
        if isinstance(known, dict):
            extra = [k for k in args if k not in known]
            if extra:   # e.g. a model glitch like {"": {}}: ignore it, don't fail the call
                audit_log.info("ignored unknown arguments for %s: %s", name, extra)
                args = {k: v for k, v in args.items() if k in known}

        risk, reason = skill.assess(args)
        if risk is Risk.BLOCKED and reason:
            audit_log.info("blocked: %s %s (%s)", name, args, reason)
            return f"Not allowed: {reason}."

        if not self.policy.allows(skill, args):
            audit_log.info("denied: %s %s", name, args)
            return f"The user did not allow {name} to run."

        try:
            result = skill.run(**args)
        except TypeError as exc:
            audit_log.warning("bad arguments for %s %s: %s", name, args, exc)
            return f"Error: wrong arguments for {name}."
        except Exception:  # a broken skill must not crash the assistant
            audit_log.exception("skill failed: %s %s", name, args)
            return f"Error: {name} failed."

        audit_log.info("ran: %s %s -> %s", name, args, result)
        return result
