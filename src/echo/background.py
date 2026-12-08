"""Running Echo in the background: one copy at a time, no window, starts with Windows.

    python -m echo --background          # asleep until "Hey Echo, come online"
    python -m echo --install-startup     # start with Windows + Start menu shortcut
    python -m echo --uninstall-startup   # remove both shortcuts
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from echo.config import PROJECT_ROOT

MUTEX_NAME = "Local\EchoAssistant.SingleInstance"
SHORTCUT_NAME = "Echo.lnk"
ERROR_ALREADY_EXISTS = 183


def claim_single_instance() -> int | None:
    """A handle if this is the only Echo running, else None. Keep the handle alive."""
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        ctypes.windll.kernel32.CloseHandle(handle)
        return None
    return handle


def send_output_to_log() -> None:
    """pythonw has no console: keep print() and crash messages in logs/background.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    path = PROJECT_ROOT / "logs" / "background.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 (lives forever)
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream


def shortcut_paths() -> list[Path]:
    programs = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return [programs / "Startup" / SHORTCUT_NAME, programs / SHORTCUT_NAME]


def pythonw() -> Path:
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    return windowless if windowless.exists() else exe


def install_shortcuts() -> list[Path]:
    """Start Echo (asleep) when Windows starts, and add Echo to the Start menu."""
    import win32com.client

    shell = win32com.client.Dispatch("WScript.Shell")
    made = []
    for path in shortcut_paths():
        path.parent.mkdir(parents=True, exist_ok=True)
        link = shell.CreateShortCut(str(path))
        link.TargetPath = str(pythonw())
        link.Arguments = "-m echo --background"
        link.WorkingDirectory = str(PROJECT_ROOT)
        link.Description = "Echo voice assistant - say \"Hey Echo, come online\""
        link.Save()
        made.append(path)
    return made


def uninstall_shortcuts() -> list[Path]:
    removed = []
    for path in shortcut_paths():
        if path.exists():
            path.unlink()
            removed.append(path)
    return removed
