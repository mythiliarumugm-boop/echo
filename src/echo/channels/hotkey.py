"""A global hotkey (works whatever window is focused), e.g. Ctrl+Alt+Space.

Windows RegisterHotKey on a background thread with its own message loop; each press
calls `on_press`. Used for push-to-talk and for stopping Echo mid-sentence.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import logging
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)

MODIFIERS = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
              "pause": 0x13, "insert": 0x2D, "home": 0x24, "end": 0x23}
WM_HOTKEY = 0x0312


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'ctrl+alt+space' -> (modifier flags, virtual-key code)."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError("empty hotkey")
    mods = 0
    for part in parts[:-1]:
        if part not in MODIFIERS:
            raise ValueError(f"unknown modifier {part!r} in hotkey {spec!r}")
        mods |= MODIFIERS[part]
    key = parts[-1]
    if key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unknown key {key!r} in hotkey {spec!r}")
    if not mods:
        raise ValueError("a global hotkey needs at least one of ctrl / alt / shift / win")
    return mods, vk


class GlobalHotkey:
    def __init__(self, spec: str, on_press: Callable[[], None]) -> None:
        self.spec = spec
        self.mods, self.vk = parse_hotkey(spec)
        self.on_press = on_press
        self.registered = threading.Event()
        self.failed = False

    def start(self) -> GlobalHotkey:
        threading.Thread(target=self._run, name="echo-hotkey", daemon=True).start()
        self.registered.wait(timeout=2)
        return self

    def _run(self) -> None:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        if not user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk):
            log.warning("hotkey %s is already used by another app; it won't work", self.spec)
            self.failed = True
            self.registered.set()
            return
        self.registered.set()
        msg = ctypes.wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.on_press()
                except Exception:
                    log.exception("hotkey handler failed")

