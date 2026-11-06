"""Short-term conversation memory shared by every brain implementation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


class Conversation:
    """A rolling window of the most recent messages."""

    def __init__(self, max_messages: int = 20) -> None:
        if max_messages < 1:
            raise ValueError("max_messages must be at least 1")
        self._max = max_messages
        self._messages: list[Message] = []

    def add_user(self, text: str) -> None:
        self._append(Message("user", text))

    def add_assistant(self, text: str) -> None:
        self._append(Message("assistant", text))

    @property
    def messages(self) -> list[Message]:
        return list(self._messages)

    @property
    def last_user_text(self) -> str:
        for message in reversed(self._messages):
            if message.role == "user":
                return message.content
        return ""

    def clear(self) -> None:
        self._messages.clear()

    def _append(self, message: Message) -> None:
        self._messages.append(message)
        overflow = len(self._messages) - self._max
        if overflow > 0:
            del self._messages[:overflow]
