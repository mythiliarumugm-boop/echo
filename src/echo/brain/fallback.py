"""Wrap a primary brain (e.g. cloud LLM) with a backup (e.g. offline rules)."""

from __future__ import annotations

import logging

from echo.brain.base import Brain
from echo.core.conversation import Conversation
from echo.core.notices import ServiceNotices
from echo.errors import BrainError

log = logging.getLogger(__name__)


class FallbackBrain:
    def __init__(self, primary: Brain, fallback: Brain,
                 notices: ServiceNotices | None = None) -> None:
        self.primary = primary
        self.fallback = fallback
        self.notices = notices

    @property
    def service(self) -> str:
        return getattr(self.primary, "service", "my language model")

    @property
    def as_backup(self) -> str:
        return getattr(self.primary, "as_backup", "a backup")

    def respond(self, conversation: Conversation) -> str:
        try:
            return self.primary.respond(conversation)
        except BrainError as exc:
            backup = getattr(self.fallback, "as_backup", "a backup")
            if self.notices is not None:
                self.notices.report_failure(self.service, exc, backup)
            else:
                log.warning("primary brain failed (%s); using fallback", exc)
            return self.fallback.respond(conversation)
