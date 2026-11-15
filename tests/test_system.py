from __future__ import annotations

import pytest

from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import SkillRegistry
from echo.skills.system_skills import register_system_skills
from echo.system.windows import (
    VK_D,
    VK_LWIN,
    VK_MEDIA_NEXT,
    VK_MEDIA_PLAY_PAUSE,
    VK_SNAPSHOT,
    VK_VOLUME_DOWN,
    VK_VOLUME_MUTE,
    VK_VOLUME_UP,
    app_key,
)


class FakeSystem:
    def __init__(self, brightness=50, can_dim=True, open_windows=("Visual Studio Code",)):
        self.keys, self.hotkeys, self.launched, self.closed = [], [], [], []
        self.brightness, self.can_dim, self.windows = brightness, can_dim, open_windows
        self.locked = self.slept = False

    def press(self, vk, times=1):
        self.keys.append((vk, times))

    def hotkey(self, *vks):
        self.hotkeys.append(vks)

    def get_brightness(self):
        return self.brightness if self.can_dim else None

    def set_brightness(self, percent):
        if self.can_dim:
            self.brightness = percent
        return self.can_dim

    def launch(self, target):
        self.launched.append(target)

    def close(self, image):
        self.closed.append(image)
        return True

    def focus(self, hint):
        return any(hint.lower() in w.lower() for w in self.windows)

    def lock(self):
        self.locked = True

    def sleep(self):
        self.slept = True


@pytest.fixture
def env():
    sysm, questions, answer = FakeSystem(), [], {"yes": True}

    def confirm(q):
        questions.append(q)
        return answer["yes"]

    reg = register_system_skills(SkillRegistry(), sysm)
    return sysm, ToolExecutor(reg, PermissionPolicy(confirm)), questions, answer


def test_volume(env):
    sysm, ex, questions, _ = env
    assert ex.execute("volume", {"action": "up"}) == "Volume up by about 10 percent."
    assert sysm.keys[-1] == (VK_VOLUME_UP, 5)
    ex.execute("volume", {"action": "down", "level": 20})
    assert sysm.keys[-1] == (VK_VOLUME_DOWN, 10)
    assert ex.execute("volume", {"action": "set", "level": 30}) == "Volume set to 30 percent."
    assert sysm.keys[-2:] == [(VK_VOLUME_DOWN, 50), (VK_VOLUME_UP, 15)]   # to 0, then up to 30
    ex.execute("volume", {"action": "mute"})
    assert sysm.keys[-1] == (VK_VOLUME_MUTE, 1) and questions == []       # no confirmation


def test_media(env):
    sysm, ex, _, _ = env
    ex.execute("media", {"action": "pause"})
    ex.execute("media", {"action": "next"})
    assert sysm.keys == [(VK_MEDIA_PLAY_PAUSE, 1), (VK_MEDIA_NEXT, 1)]
    assert "Media actions" in ex.execute("media", {"action": "rewind"})


def test_brightness(env):
    sysm, ex, _, _ = env
    assert ex.execute("brightness", {"action": "get"}) == "Brightness is 50 percent."
    assert ex.execute("brightness", {"action": "up"}) == "Brightness set to 60 percent."
    assert ex.execute("brightness", {"action": "set", "level": 150}) == (
        "Brightness set to 100 percent.")
    sysm.can_dim = False
    assert "can't" in ex.execute("brightness", {"action": "down"})


def test_windows_and_screenshot(env):
    sysm, ex, _, _ = env
    assert ex.execute("switch_to_app", {"app": "vscode"}) == "Switched to Visual Studio Code."
    assert "couldn't find" in ex.execute("switch_to_app", {"app": "excel"})
    ex.execute("show_desktop")
    ex.execute("take_screenshot")
    assert sysm.hotkeys == [(VK_LWIN, VK_D), (VK_LWIN, VK_SNAPSHOT)]


def test_close_app_asks_first(env):
    sysm, ex, questions, answer = env
    answer["yes"] = False
    assert "did not allow" in ex.execute("close_app", {"app": "word"})
    assert questions == ["Should I close Word? Any unsaved work will prompt you to save."]
    assert sysm.closed == []
    answer["yes"] = True
    ex.execute("close_app", {"app": "microsoft word"})
    assert sysm.closed == ["WINWORD.EXE"]


def test_lock_and_sleep_ask_first(env):
    sysm, ex, questions, answer = env
    answer["yes"] = False
    ex.execute("lock_pc")
    ex.execute("sleep_pc")
    assert not sysm.locked and not sysm.slept
    assert questions == ["Should I lock the PC now?", "Should I put the PC to sleep now?"]
    answer["yes"] = True
    ex.execute("lock_pc")
    assert sysm.locked


@pytest.mark.parametrize(("said", "key"), [("VS Code", "vs code"), ("calc", "calculator"),
                                           ("Google Chrome", "chrome"), ("winword", None),
                                           ("explorer", "file explorer")])
def test_app_aliases(said, key):
    assert app_key(said) == key
