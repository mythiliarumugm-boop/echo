"""Keyboard-and-screen channel: `python -m echo --text`. No microphone needed."""

from __future__ import annotations


class ConsoleInput:
    def hear(self) -> str | None:
        try:
            return input("You: ").strip()
        except EOFError:
            raise KeyboardInterrupt from None


class ConsoleOutput:
    def __init__(self, assistant_name: str = "Echo") -> None:
        self.name = assistant_name

    def say(self, text: str) -> None:
        print(f"{self.name}: {text}")
