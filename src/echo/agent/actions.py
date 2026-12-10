"""Echo's hands: mouse, keyboard, scrolling and switching windows.

These are the raw moves only. They never run on their own: the agent's skills
(echo.agent.skills) call them, through the ToolExecutor, after echo.agent.guard
has decided whether the move is safe, needs a yes, or is blocked.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time
from collections.abc import Callable
from typing import Protocol

from echo.agent.perception import app_name, make_dpi_aware, window_title

# -- key names --------------------------------------------------------------------------
MODIFIERS = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
             "windows": 0x5B}
NAMED_KEYS = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "space": 0x20,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28,
    "left": 0x25, "right": 0x27, "capslock": 0x14, "printscreen": 0x2C, "menu": 0x5D,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
PUNCTUATION = {";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
               "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE, "plus": 0xBB, "minus": 0xBD}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D}
_ALIASES = {"page up": "pageup", "page down": "pagedown", "pgup": "pageup", "pgdn": "pagedown",
            "arrow up": "up", "arrow down": "down", "arrow left": "left", "arrow right": "right",
            "cmd": "win", "command": "ctrl", "ctl": "ctrl", "spacebar": "space"}


def normalise_keys(keys: str) -> str:
    """'Control + S' -> 'ctrl+s' (the form used in questions, the audit log and the guard)."""
    parts = [" ".join(p.lower().split()) for p in keys.replace(" + ", "+").split("+")]
    parts = [_ALIASES.get(p, p) for p in parts if p]
    return "+".join("ctrl" if p == "control" else "win" if p == "windows" else p
                    for p in parts)


def parse_keys(keys: str) -> list[int]:
    """'ctrl+shift+s' -> virtual-key codes, modifiers first. ValueError if unknown."""
    codes: list[int] = []
    for part in normalise_keys(keys).split("+"):
        if part in MODIFIERS:
            code = MODIFIERS[part]
        elif part in NAMED_KEYS:
            code = NAMED_KEYS[part]
        elif part in PUNCTUATION:
            code = PUNCTUATION[part]
        elif len(part) == 1 and part.isalnum():
            code = ord(part.upper())
        else:
            raise ValueError(f"unknown key {part!r}")
        codes.append(code)
    if not codes or all(c in MODIFIERS.values() for c in codes):
        raise ValueError("no key to press")
    return codes


class FocusLost(Exception):
    """Another window came to the front (usually: the user did something). Echo stops
    rather than typing or clicking into a window it never looked at."""

    def __init__(self, done: int = 0) -> None:
        super().__init__(f"focus lost after {done}")
        self.done = done  # characters typed before stopping


class Stopped(FocusLost):
    """The user said "Echo, stop" or pressed the hotkey: stop mid-action."""

    def __init__(self, done: int = 0) -> None:
        Exception.__init__(self, f"stopped after {done}")
        self.done = done


class Desktop(Protocol):
    """Every move takes the window Echo looked at (`hwnd`) and raises FocusLost instead of
    acting if that window isn't in front, or (for clicks) another window covers the spot."""
    def foreground(self) -> int: ...
    def bring_to_front(self, hwnd: int) -> bool: ...
    def find_window(self, name: str) -> tuple[int, str, str] | None: ...  # hwnd, title, app
    def click(self, hwnd: int, x: int, y: int, right: bool = False,
              double: bool = False) -> None: ...
    def scroll(self, hwnd: int, x: int, y: int, clicks: int,
               horizontal: bool = False) -> None: ...
    def type_text(self, hwnd: int, text: str) -> None: ...
    def press(self, hwnd: int, keys: str) -> None: ...
    def all_windows(self) -> set[int]: ...  # every top-level window that exists now
    def user_idle_seconds(self) -> float: ...  # since the user's (not Echo's) last input


# -- Windows implementation (SendInput) --------------------------------------------------
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSE_LEFTDOWN, MOUSE_LEFTUP, MOUSE_RIGHTDOWN, MOUSE_RIGHTUP = 0x2, 0x4, 0x8, 0x10
MOUSE_WHEEL, MOUSE_HWHEEL, WHEEL_DELTA = 0x800, 0x1000, 120


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _UNION)]


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    if vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    return _INPUT(INPUT_KEYBOARD, _UNION(ki=_KEYBDINPUT(vk, scan, flags, 0, 0)))


def _mouse(flags: int, data: int = 0) -> _INPUT:
    return _INPUT(INPUT_MOUSE, _UNION(mi=_MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)))


class WindowsDesktop:
    def __init__(self, delay: float = 0.03) -> None:
        make_dpi_aware()  # clicks land on the same pixels UI Automation reported
        self.user32 = ctypes.windll.user32
        self.kernel32 = ctypes.windll.kernel32
        self.kernel32.GetTickCount.restype = wt.DWORD
        self.delay = delay
        self.should_stop: Callable[[], bool] = lambda: False  # set by the agent loop
        self._own_until = 0      # tick count until which the latest input was Echo's own
        self._user_tick = self._last_input_tick()

    def _send(self, *inputs: _INPUT) -> None:
        array = (_INPUT * len(inputs))(*inputs)
        self.user32.SendInput(len(inputs), array, ctypes.sizeof(_INPUT))
        self._mark_own_input()

    # -- who is using the PC ---------------------------------------------------------------
    def _mark_own_input(self) -> None:
        self._own_until = int(self.kernel32.GetTickCount()) + 60  # (input lands a bit later)

    def _last_input_tick(self) -> int:
        info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
        return int(info.dwTime) if self.user32.GetLastInputInfo(ctypes.byref(info)) else 0

    def user_idle_seconds(self) -> float:
        """Seconds since the user's last key press or mouse move. Echo's own input is left
        out: input that arrived while Echo was sending some is counted as Echo's."""
        last = self._last_input_tick()
        if last > self._own_until:
            self._user_tick = last
        now = int(self.kernel32.GetTickCount())
        return max(0.0, ((now - self._user_tick) & 0xFFFFFFFF) / 1000.0)

    def all_windows(self) -> set[int]:
        found: set[int] = set()
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _):
            found.add(int(hwnd))
            return True

        self.user32.EnumWindows(enum_proc(callback), 0)
        return found

    def foreground(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def bring_to_front(self, hwnd: int) -> bool:
        if self.foreground() == hwnd:
            return True
        if self.user32.IsIconic(hwnd):
            self.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # Windows only lets the app that last had input change the foreground window;
        # a harmless Alt tap counts as input.
        self._send(_key(0x12), _key(0x12, flags=KEYEVENTF_KEYUP))
        self.user32.SetForegroundWindow(hwnd)
        for _ in range(20):
            if self.foreground() == hwnd:
                return True
            time.sleep(0.05)
        return False

    def find_window(self, name: str) -> tuple[int, str, str] | None:
        """(hwnd, title, app) of a visible top-level window matching `name` by title or app."""
        found = self.find_windows(name)
        return found[0] if found else None

    def find_windows(self, name: str) -> list[tuple[int, str, str]]:
        """Every visible top-level window matching `name`, front-most first."""
        wanted = name.lower().strip()
        if not wanted:
            return []
        found: list[tuple[int, str, str]] = []
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _):
            if self.user32.IsWindowVisible(hwnd) and not self.user32.GetWindow(hwnd, 4):
                title = window_title(hwnd)  # (GetWindow 4 = owner: skip owned pop-ups)
                app = app_name(hwnd) if title else ""
                if title and (wanted in title.lower() or wanted == app):
                    found.append((int(hwnd), title, app))
            return True

        self.user32.EnumWindows(enum_proc(callback), 0)
        return found

    def _check(self, hwnd: int, done: int = 0) -> None:
        if self.should_stop():
            raise Stopped(done)
        if self.foreground() != hwnd:
            raise FocusLost(done)

    def _check_point(self, hwnd: int, x: int, y: int) -> None:
        """The spot must belong to the window Echo looked at (not a pop-up on top of it)."""
        self._check(hwnd)
        at = self.user32.WindowFromPoint(wt.POINT(int(x), int(y)))
        root = self.user32.GetAncestor(at, 2) if at else 0  # GA_ROOT
        if root and int(root) != hwnd:
            raise FocusLost()

    def click(self, hwnd: int, x: int, y: int, right: bool = False,
              double: bool = False) -> None:
        self._check_point(hwnd, x, y)
        self.user32.SetCursorPos(int(x), int(y))
        self._mark_own_input()
        time.sleep(self.delay)
        self._check_point(hwnd, x, y)
        down, up = (MOUSE_RIGHTDOWN, MOUSE_RIGHTUP) if right else (MOUSE_LEFTDOWN, MOUSE_LEFTUP)
        for _ in range(2 if double else 1):
            self._send(_mouse(down), _mouse(up))
            time.sleep(self.delay)

    def scroll(self, hwnd: int, x: int, y: int, clicks: int, horizontal: bool = False) -> None:
        self._check_point(hwnd, x, y)
        self.user32.SetCursorPos(int(x), int(y))
        self._mark_own_input()
        time.sleep(self.delay)
        self._check(hwnd)
        self._send(_mouse(MOUSE_HWHEEL if horizontal else MOUSE_WHEEL, clicks * WHEEL_DELTA))

    def type_text(self, hwnd: int, text: str) -> None:
        for done, ch in enumerate(text.replace("\r\n", "\n")):
            self._check(hwnd, done)  # before EVERY character: stop the moment focus moves
            if ch == "\n":
                self._send(_key(0x0D), _key(0x0D, flags=KEYEVENTF_KEYUP))
            elif ch == "\t":
                self._send(_key(0x09), _key(0x09, flags=KEYEVENTF_KEYUP))
            else:
                for unit in _utf16(ch):  # emoji etc. are two UTF-16 units
                    self._send(_key(scan=unit, flags=KEYEVENTF_UNICODE),
                               _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
            time.sleep(0.004)

    def press(self, hwnd: int, keys: str) -> None:
        codes = parse_keys(keys)
        self._check(hwnd)
        self._send(*[_key(c) for c in codes])
        self._send(*[_key(c, flags=KEYEVENTF_KEYUP) for c in reversed(codes)])
        time.sleep(self.delay)


def _utf16(ch: str) -> list[int]:
    data = ch.encode("utf-16-le")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
