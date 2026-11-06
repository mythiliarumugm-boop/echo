"""Wrap a primary brain (e.g. cloud LLM) with a backup (e.g. offline rules)."""

from __future__ import annotations

import logging

from echo.brain.base import Brain
from echo.core.conversation import Conversation
from echo.errors import BrainError

log = logging.getLogger(__name__)


class FallbackBrain:
    def __init__(self, primary: Brain, fallback: Brain) -> None:
        self.primary = primary
        self.fallback = fallback

    def respond(self, conversation: Conversation) -> str:
        try:
            return self.primary.respond(conversation)
        except BrainError as exc:
            log.warning("primary brain failed (%s); using fallback", exc)
            return self.fallback.respond(conversation)
