from __future__ import annotations

from typing import Protocol


class InputChannel(Protocol):
    def hear(self) -> str | None:
        """Return what the user said.

        None  -> nobody spoke (stay quiet and keep listening)
        ''    -> something was said but not understood
        """
        ...


class OutputChannel(Protocol):
    def say(self, text: str) -> None: ...
