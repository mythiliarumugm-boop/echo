"""Real Windows implementation of system controls (ctypes + PowerShell; no extra packages)."""

from __future__ import annotations

import ctypes
import os
import subprocess
import time
from typing import Protocol

# Virtual-key codes
VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_STOP, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB2, 0xB3
VK_LWIN, VK_D, VK_SNAPSHOT = 0x5B, 0x44, 0x2C
KEYEVENTF_KEYUP = 0x0002
VOLUME_STEP_PERCENT = 2  # each volume key press moves Windows volume by 2 %

# App name -> (what to launch, process image name for closing, window-title hint)
APPS: dict[str, tuple[str, str, str]] = {
    "notepad": ("notepad.exe", "notepad.exe", "Notepad"),
    "calculator": ("calc.exe", "CalculatorApp.exe", "Calculator"),
    "paint": ("mspaint.exe", "mspaint.exe", "Paint"),
    "chrome": ("chrome.exe", "chrome.exe", "Google Chrome"),
    "edge": ("msedge.exe", "msedge.exe", "Edge"),
    "file explorer": ("explorer.exe", "", "File Explorer"),
    "word": ("winword.exe", "WINWORD.EXE", "Word"),
    "excel": ("excel.exe", "EXCEL.EXE", "Excel"),
    "powerpoint": ("powerpnt.exe", "POWERPNT.EXE", "PowerPoint"),
    "vs code": ("code", "Code.exe", "Visual Studio Code"),
    "spotify": ("spotify:", "Spotify.exe", "Spotify"),
    "settings": ("ms-settings:", "SystemSettings.exe", "Settings"),
    "terminal": ("wt.exe", "WindowsTerminal.exe", "Terminal"),
    "teams": ("msteams:", "ms-teams.exe", "Teams"),
}
ALIASES = {"calc": "calculator", "explorer": "file explorer", "files": "file explorer",
           "vscode": "vs code", "visual studio code": "vs code", "code": "vs code",
           "microsoft edge": "edge", "google chrome": "chrome", "browser": "edge",
           "ms word": "word", "microsoft word": "word", "cmd": "terminal",
           "command prompt": "terminal", "powershell": "terminal", "power point": "powerpoint"}


def app_key(name: str) -> str | None:
    key = " ".join(name.lower().replace(".exe", "").split())
    key = ALIASES.get(key, key)
    return key if key in APPS else None


class SystemControl(Protocol):
    def press(self, vk: int, times: int = 1) -> None: ...
    def hotkey(self, *vks: int) -> None: ...
    def get_brightness(self) -> int | None: ...
    def set_brightness(self, percent: int) -> bool: ...
    def launch(self, target: str) -> None: ...
    def close(self, image: str) -> bool: ...
    def focus(self, title_hint: str) -> bool: ...
    def lock(self) -> None: ...
    def sleep(self) -> None: ...


class WindowsSystem:
    """The real thing. Every method is a single, well-known Windows call."""

    def __init__(self) -> None:
        self.user32 = ctypes.windll.user32  # type: ignore[attr-defined]

    def press(self, vk: int, times: int = 1) -> None:
        for _ in range(times):
            self.user32.keybd_event(vk, 0, 0, 0)
            self.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.01)

    def hotkey(self, *vks: int) -> None:
        for vk in vks:
            self.user32.keybd_event(vk, 0, 0, 0)
        for vk in reversed(vks):
            self.user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)

    def _powershell(self, script: str) -> str:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=15,
                             creationflags=0x08000000)  # CREATE_NO_WINDOW
        return out.stdout.strip() if out.returncode == 0 else ""

    def get_brightness(self) -> int | None:
        value = self._powershell("(Get-CimInstance -Namespace root/WMI "
                                 "-ClassName WmiMonitorBrightness).CurrentBrightness")
        return int(value.split()[0]) if value[:1].isdigit() else None

    def set_brightness(self, percent: int) -> bool:
        ok = self._powershell(
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods; "
            f"if ($m) {{ Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
            f"-Arguments @{{Timeout=1; Brightness={int(percent)}}} | Out-Null; 'ok' }}")
        return ok == "ok"

    def launch(self, target: str) -> None:
        os.startfile(target)  # type: ignore[attr-defined]

    def close(self, image: str) -> bool:
        # Graceful close (no /F): apps can still ask to save unsaved work.
        out = subprocess.run(["taskkill", "/IM", image], capture_output=True, text=True,
                             creationflags=0x08000000)
        return out.returncode == 0

    def focus(self, title_hint: str) -> bool:
        found = []
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _):
            if self.user32.IsWindowVisible(hwnd):
                length = self.user32.GetWindowTextLengthW(hwnd)
                if length:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    self.user32.GetWindowTextW(hwnd, buf, length + 1)
                    if title_hint.lower() in buf.value.lower():
                        found.append(hwnd)
                        return False
            return True

        self.user32.EnumWindows(enum_proc(callback), 0)
        if not found:
            return False
        self.user32.ShowWindow(found[0], 9)  # SW_RESTORE
        return bool(self.user32.SetForegroundWindow(found[0]))

    def lock(self) -> None:
        self.user32.LockWorkStation()

    def sleep(self) -> None:
        ctypes.windll.powrprof.SetSuspendState(False, False, False)  # type: ignore[attr-defined]
