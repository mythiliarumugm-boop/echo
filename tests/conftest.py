from __future__ import annotations

import pytest

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import SkillRegistry
from echo.skills.builtin import register_builtin_skills


class ScriptedInput:
    """Plays back a fixed list of utterances, then simulates Ctrl+C."""

    def __init__(self, lines):
        self.lines = list(lines)

    def hear(self):
        if not self.lines:
            raise KeyboardInterrupt
        return self.lines.pop(0)


class RecordingOutput:
    def __init__(self):
        self.said: list[str] = []

    def say(self, text):
        self.said.append(text)


@pytest.fixture
def registry() -> SkillRegistry:
    return register_builtin_skills(SkillRegistry())


@pytest.fixture
def executor(registry) -> ToolExecutor:
    return ToolExecutor(registry, PermissionPolicy())


@pytest.fixture(autouse=True)
def no_side_effects(monkeypatch):
    """Tests must never open real browsers or apps."""
    opened: list[str] = []
    monkeypatch.setattr("webbrowser.open", lambda url, *a, **k: opened.append(url) or True)
    monkeypatch.setattr("os.startfile", lambda path, *a, **k: opened.append(path), raising=False)
    return opened
