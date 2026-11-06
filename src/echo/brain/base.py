from __future__ import annotations

from typing import Protocol

from echo.core.conversation import Conversation


class Brain(Protocol):
    """Anything that can read the conversation so far and produce Echo's next reply.

    The latest user message is `conversation.last_user_text`. Brains may call skills
    through a ToolExecutor; they must return plain text suitable for speaking.
    """

    def respond(self, conversation: Conversation) -> str: ...
